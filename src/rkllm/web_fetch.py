from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import quote
from urllib.parse import urljoin
from urllib.parse import urlparse
import http.client
import ipaddress
import re
import socket
import ssl
import time
import zlib

ALLOWED_SCHEMES = ("http", "https")
ALLOWED_PORTS = {80, 443}
ALLOWED_CONTENT_TYPES = (
    "text/html",
    "application/xhtml+xml",
    "text/plain",
    "text/markdown",
    "application/json",
    "application/xml",
    "text/xml",
    "application/rss+xml",
    "application/atom+xml",
)
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "local",
    "metadata.google.internal",
    "metadata",
    "wpad",
    "isatap",
}
BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".localdomain",
    ".internal",
    ".intranet",
    ".lan",
    ".home",
    ".home.arpa",
    ".corp",
    ".private",
    ".ts.net",
    ".invalid",
    ".arpa",
)
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_DNS_TLD_RE = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$")
_TAILSCALE_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_ULA = ipaddress.ip_network("fd7a:115c:a1e0::/48")

_MAX_GZIP_MEMBERS = 64
_UNTRUSTED_WEB_TAG_RE = re.compile(
    r"<(/?)untrusted_web_content\b([^>]*)>", flags=re.IGNORECASE
)
DEFAULT_TIMEOUT_S = 10.0
DEFAULT_MAX_BYTES = 1_500_000
DEFAULT_MAX_CHARS = 12_000
DEFAULT_MAX_REDIRECTS = 4
USER_AGENT = "rkllm-cli/2.0 (+local-web-fetch)"


class WebFetchError(Exception):
    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class WebFetchResult:
    url: str
    final_url: str
    status: int
    content_type: str
    title: str
    content: str
    truncated: bool

    @property
    def wrapped_content(self) -> str:
        safe_url = (
            self.final_url.replace("&", "&amp;")
            .replace('"', "&quot;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\r", "")
            .replace("\n", "")
        )
        safe_content = _UNTRUSTED_WEB_TAG_RE.sub(
            r"&lt;\1untrusted_web_content\2&gt;", self.content
        )
        safe_title = _UNTRUSTED_WEB_TAG_RE.sub(
            r"&lt;\1untrusted_web_content\2&gt;", self.title
        )
        header = f"Title: {safe_title}\n\n" if safe_title else ""
        note = "\n\n[Truncated]" if self.truncated else ""
        return (
            f'<untrusted_web_content url="{safe_url}">\n'
            f"{header}{safe_content}{note}\n"
            "</untrusted_web_content>"
        )

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "final_url": self.final_url,
            "status": self.status,
            "content_type": self.content_type,
            "title": self.title,
            "truncated": self.truncated,
            "content": self.content,
            "wrapped_content": self.wrapped_content,
        }


def is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    # Unwrap IPv4-mapped IPv6 addresses (e.g., ::ffff:127.0.0.1, ::ffff:100.64.0.1)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not ip.is_global:
        return False
    if isinstance(ip, ipaddress.IPv4Address) and ip in _TAILSCALE_CGNAT:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip in _TAILSCALE_ULA:
        return False
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast:
        return False
    if ip.is_reserved or ip.is_unspecified:
        return False
    return True


def _encode_path_and_query(path: str, query: str) -> str:
    encoded_path = quote(path or "/", safe="/:@!$&'()*+,;=%-._~")
    if query:
        encoded_query = quote(query, safe="/?:@!$&'()*+,;=%-._~")
        return f"{encoded_path}?{encoded_query}"
    return encoded_path


def _format_host_header(scheme: str, hostname: str, port: int) -> str:
    host_display = hostname
    try:
        if isinstance(ipaddress.ip_address(hostname), ipaddress.IPv6Address):
            host_display = f"[{hostname}]"
    except ValueError:
        pass
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        return host_display
    return f"{host_display}:{port}"


def _validate_public_domain_hostname(hostname: str) -> str:
    """Ensure hostname is a valid non-local DNS domain name (rejects IPs, localhost, single-label & local domains)."""
    if not hostname:
        raise WebFetchError("URL is missing a hostname.")

    # Reject IPv4/IPv6 literals (including zone-indexed IPv6 like fe80::1%eth0)
    bare_ip = hostname.split("%", 1)[0]
    try:
        ipaddress.ip_address(bare_ip)
    except ValueError:
        pass
    else:
        raise WebFetchError(
            f"Blocked direct IP address URL ('{hostname}'); use a public domain name.",
            status_code=403,
        )

    if "%" in hostname or ":" in hostname:
        raise WebFetchError(
            f"Blocked non-domain hostname '{hostname}'.",
            status_code=403,
        )

    # Convert internationalized domain names to canonical ASCII punycode before validation
    try:
        ascii_host = hostname.encode("idna").decode("ascii").lower().rstrip(".")
    except UnicodeError as exc:
        raise WebFetchError(
            f"Invalid domain name '{hostname}': {exc}", status_code=400
        ) from exc

    if not ascii_host or len(ascii_host) > 253:
        raise WebFetchError(f"Invalid domain name '{hostname}'.", status_code=400)

    if ascii_host in BLOCKED_HOSTNAMES or any(
        ascii_host.endswith(sfx) for sfx in BLOCKED_SUFFIXES
    ):
        raise WebFetchError(
            f"Blocked internal hostname '{ascii_host}'.", status_code=403
        )

    labels = ascii_host.split(".")
    if len(labels) < 2:
        raise WebFetchError(
            f"Blocked single-label hostname '{ascii_host}'; a public domain name is required.",
            status_code=403,
        )

    for label in labels:
        if not _DNS_LABEL_RE.fullmatch(label):
            raise WebFetchError(
                f"Invalid domain name '{ascii_host}'.", status_code=400
            )

    # RFC 1123 / ICANN TLDs are alphabetic or xn-- punycode; rejecting numeric/hex
    # final labels also blocks dotted-octal, dotted-hex, and shorthand IPv4 literals.
    if not _DNS_TLD_RE.fullmatch(labels[-1]):
        raise WebFetchError(
            f"Blocked direct IP address or non-domain hostname ('{ascii_host}').",
            status_code=403,
        )

    return ascii_host


def validate_url_and_resolve_all(
    url: str,
    *,
    resolver=socket.getaddrinfo,
) -> tuple[str, str, int, str, list[str]]:
    """Validate URL scheme/host/port/DNS and return (scheme, host, port, path_and_query, pinned_ips)."""
    parsed = urlparse(url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise WebFetchError(
            f"Blocked URL scheme '{parsed.scheme}'; only http/https allowed."
        )
    if parsed.username or parsed.password:
        raise WebFetchError("URLs with embedded credentials are not allowed.")

    raw_hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    hostname = _validate_public_domain_hostname(raw_hostname)

    try:
        port = parsed.port
    except ValueError as exc:
        raise WebFetchError(f"Invalid port in URL: {exc}") from exc
    if port is None:
        port = 443 if scheme == "https" else 80
    if port not in ALLOWED_PORTS:
        raise WebFetchError(
            f"Blocked port {port}; only ports 80 and 443 are allowed.",
            status_code=403,
        )

    try:
        addrinfos = resolver(hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise WebFetchError(
            f"DNS resolution failed for '{hostname}': {exc}", status_code=502
        ) from exc
    resolved_ips = []
    for _family, _socktype, _proto, _canonname, sockaddr in addrinfos:
        ip_str = sockaddr[0]
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    if not resolved_ips:
        raise WebFetchError(
            f"No IP addresses resolved for '{hostname}'.", status_code=502
        )

    for ip_str in resolved_ips:
        if not is_public_ip(ip_str):
            raise WebFetchError(
                f"Blocked non-public IP address '{ip_str}' for host '{hostname}'.",
                status_code=403,
            )

    path_and_query = _encode_path_and_query(parsed.path, parsed.query)
    return scheme, hostname, port, path_and_query, resolved_ips


def validate_url_and_resolve(
    url: str,
    *,
    resolver=socket.getaddrinfo,
) -> tuple[str, str, int, str, str]:
    """Validate URL scheme/host/port/DNS and return (scheme, host, port, path_and_query, pinned_ip)."""
    scheme, hostname, port, path_and_query, resolved_ips = validate_url_and_resolve_all(
        url, resolver=resolver
    )
    return scheme, hostname, port, path_and_query, resolved_ips[0]


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, hostname: str, pinned_ip: str, port: int, timeout: float):
        super().__init__(hostname, port=port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, hostname: str, pinned_ip: str, port: int, timeout: float):
        ctx = ssl.create_default_context()
        super().__init__(hostname, port=port, timeout=timeout, context=ctx)
        self._pinned_ip = pinned_ip
        self._orig_hostname = hostname

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(
                raw_sock, server_hostname=self._orig_hostname
            )
        except BaseException:
            try:
                raw_sock.close()
            except OSError:
                pass
            raise


def _decompress_gzip_bounded(raw: bytes, max_bytes: int) -> bytes:
    """Decompress single- or multi-member gzip strictly within max_bytes."""
    remaining = raw
    out_chunks: list[bytes] = []
    total = 0
    members = 0
    while remaining:
        members += 1
        if members > _MAX_GZIP_MEMBERS:
            raise WebFetchError(
                f"Upstream gzip response exceeded maximum member count ({_MAX_GZIP_MEMBERS}).",
                status_code=413,
            )
        try:
            decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
            budget = max_bytes - total + 1
            part = decomp.decompress(remaining, budget)
            total += len(part)
            if total > max_bytes or decomp.unconsumed_tail:
                raise WebFetchError(
                    f"Decompressed response exceeded maximum size ({max_bytes} bytes).",
                    status_code=413,
                )
            out_chunks.append(part)
            flushed = decomp.flush(max_bytes - total + 1)
            total += len(flushed)
            if total > max_bytes or not decomp.eof:
                if total > max_bytes:
                    raise WebFetchError(
                        f"Decompressed response exceeded maximum size ({max_bytes} bytes).",
                        status_code=413,
                    )
                raise WebFetchError(
                    "Truncated or invalid gzip response from upstream.",
                    status_code=502,
                )
            out_chunks.append(flushed)
            remaining = decomp.unused_data
        except zlib.error as exc:
            raise WebFetchError(
                f"Invalid gzip response from upstream: {exc}",
                status_code=502,
            ) from exc
    return b"".join(out_chunks)


def _read_bounded_body(
    response: http.client.HTTPResponse,
    max_bytes: int,
    *,
    deadline: float | None = None,
    sock: socket.socket | None = None,
) -> bytes:
    encoding = (response.getheader("Content-Encoding") or "").lower().strip()
    raw_chunks: list[bytes] = []
    total = 0
    while True:
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WebFetchError("Upstream request timed out.", status_code=504)
            if sock is not None:
                try:
                    sock.settimeout(remaining)
                except OSError:
                    pass
        chunk = response.read(16384)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise WebFetchError(
                f"Response exceeded maximum size limit ({max_bytes} bytes).",
                status_code=413,
            )
        raw_chunks.append(chunk)
    raw = b"".join(raw_chunks)
    if encoding in ("gzip", "x-gzip"):
        return _decompress_gzip_bounded(raw, max_bytes)
    return raw


class _ReadableHTMLParser(HTMLParser):
    _SKIP_TAGS = {
        "script",
        "style",
        "noscript",
        "svg",
        "nav",
        "footer",
        "aside",
        "iframe",
        "template",
        "canvas",
        "form",
    }
    _BLOCK_TAGS = {
        "p",
        "div",
        "section",
        "article",
        "main",
        "header",
        "blockquote",
        "tr",
        "table",
        "hr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self._in_pre = False
        self._in_code = False
        self._title_parts: list[str] = []
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = True
        elif t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(t[1])
            self._parts.append(f"\n\n{'#' * level} ")
        elif t == "br":
            self._parts.append("\n")
        elif t == "li":
            self._parts.append("\n- ")
        elif t == "pre":
            self._in_pre = True
            self._parts.append("\n\n```\n")
        elif t == "code" and not self._in_pre:
            self._in_code = True
            self._parts.append("`")
        elif t in self._BLOCK_TAGS:
            self._parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = False
        elif t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._parts.append("\n\n")
        elif t == "pre":
            self._in_pre = False
            self._parts.append("\n```\n\n")
        elif t == "code" and self._in_code:
            self._in_code = False
            self._parts.append("`")
        elif t in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._in_pre:
            self._parts.append(data)
        else:
            collapsed = re.sub(r"[ \t\r\n]+", " ", data)
            if collapsed:
                self._parts.append(collapsed)

    @property
    def title(self) -> str:
        return re.sub(r"\s+", " ", "".join(self._title_parts)).strip()

    @property
    def markdown(self) -> str:
        raw = "".join(self._parts)
        # Clean spaces around newlines and collapse excessive blank lines
        lines = [line.rstrip() for line in raw.splitlines()]
        cleaned = "\n".join(lines)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned.strip()


def extract_readable_text(body: bytes, content_type: str) -> tuple[str, str]:
    charset = "utf-8"
    m = re.search(r"charset=([^\s;]+)", content_type, flags=re.IGNORECASE)
    if m:
        charset = m.group(1).strip("\"'")
    try:
        text = body.decode(charset, errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")

    mime = content_type.split(";", 1)[0].strip().lower()
    if mime in ("text/html", "application/xhtml+xml"):
        parser = _ReadableHTMLParser()
        parser.feed(text)
        parser.close()
        return parser.title, parser.markdown
    return "", text.strip()


def fetch_public_bytes(
    url: str,
    *,
    allowed_content_types: tuple[str, ...] | frozenset[str] = ALLOWED_CONTENT_TYPES,
    accept_header: str = "text/html, text/markdown, text/plain, application/json;q=0.9, */*;q=0.1",
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = DEFAULT_TIMEOUT_S,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    resolver=socket.getaddrinfo,
    connection_factory=None,
) -> tuple[str, int, str, bytes]:
    """Fetch raw bytes from a public HTTP/HTTPS URL with strict SSRF, DNS-pinning, and size guardrails."""
    current_url = url.strip()
    deadline = time.monotonic() + max(0.1, float(timeout))

    for _hop in range(max_redirects + 1):
        scheme, hostname, port, path_and_query, resolved_ips = (
            validate_url_and_resolve_all(current_url, resolver=resolver)
        )
        host_header = _format_host_header(scheme, hostname, port)
        last_exc: Exception | None = None
        next_redirect_url: str | None = None

        for idx, pinned_ip in enumerate(resolved_ips):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WebFetchError(
                    f"Timed out fetching '{current_url}'.", status_code=504
                )

            if connection_factory is not None:
                conn = connection_factory(scheme, hostname, pinned_ip, port, remaining)
            elif scheme == "https":
                conn = _PinnedHTTPSConnection(hostname, pinned_ip, port, remaining)
            else:
                conn = _PinnedHTTPConnection(hostname, pinned_ip, port, remaining)

            try:
                conn.request(
                    "GET",
                    path_and_query,
                    headers={
                        "Host": host_header,
                        "User-Agent": USER_AGENT,
                        "Accept": accept_header,
                        "Accept-Encoding": "gzip, identity",
                        "Connection": "close",
                    },
                )
                resp = conn.getresponse()
                status = resp.status

                if status in (301, 302, 303, 307, 308):
                    location = resp.getheader("Location")
                    resp.read(0)
                    if not location:
                        raise WebFetchError(
                            f"Redirect ({status}) without Location header.",
                            status_code=502,
                        )
                    next_redirect_url = urljoin(current_url, location)
                    if (
                        scheme == "https"
                        and urlparse(next_redirect_url).scheme.lower() == "http"
                    ):
                        raise WebFetchError(
                            "Blocked insecure HTTPS-to-HTTP redirect downgrade.",
                            status_code=403,
                        )
                    break

                if status >= 400:
                    raise WebFetchError(
                        f"Upstream returned HTTP {status} for {current_url}.",
                        status_code=502,
                    )

                content_type = resp.getheader("Content-Type") or "text/plain"
                mime = content_type.split(";", 1)[0].strip().lower()
                if mime not in allowed_content_types:
                    raise WebFetchError(
                        f"Unsupported content type '{mime}'.",
                        status_code=415,
                    )

                body = _read_bounded_body(
                    resp,
                    max_bytes=max_bytes,
                    deadline=deadline,
                    sock=getattr(conn, "sock", None),
                )
                return current_url, status, content_type, body
            except WebFetchError:
                raise
            except (TimeoutError, socket.timeout) as exc:
                last_exc = exc
                if idx + 1 < len(resolved_ips) and deadline - time.monotonic() > 0:
                    continue
                raise WebFetchError(
                    f"Timed out fetching '{current_url}': {exc}", status_code=504
                ) from exc
            except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
                last_exc = exc
                # Retry next validated IP (e.g. IPv6 -> IPv4 fallback on IPv4-only networks)
                if idx + 1 < len(resolved_ips) and isinstance(exc, OSError):
                    continue
                raise WebFetchError(
                    f"Failed to fetch '{current_url}': {exc}", status_code=502
                ) from exc
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

        if next_redirect_url is not None:
            current_url = next_redirect_url
            continue
        if last_exc is not None:
            raise WebFetchError(
                f"Failed to fetch '{current_url}': {last_exc}", status_code=502
            ) from last_exc

    raise WebFetchError(
        f"Too many redirects (>{max_redirects}) fetching '{url}'.",
        status_code=502,
    )


def safe_web_fetch(
    url: str,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = DEFAULT_TIMEOUT_S,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    resolver=socket.getaddrinfo,
    connection_factory=None,
) -> WebFetchResult:
    """Fetch a public HTTP/HTTPS URL with strict SSRF, DNS-pinning, and size guardrails."""
    clamped_chars = max(500, min(32_000, int(max_chars)))
    final_url, status, content_type, body = fetch_public_bytes(
        url,
        allowed_content_types=ALLOWED_CONTENT_TYPES,
        max_bytes=max_bytes,
        timeout=timeout,
        max_redirects=max_redirects,
        resolver=resolver,
        connection_factory=connection_factory,
    )
    mime = content_type.split(";", 1)[0].strip().lower()
    title, text = extract_readable_text(body, content_type)
    truncated = len(text) > clamped_chars
    if truncated:
        text = text[:clamped_chars]
    return WebFetchResult(
        url=url,
        final_url=final_url,
        status=status,
        content_type=mime,
        title=title,
        content=text,
        truncated=truncated,
    )
