from dataclasses import dataclass
from typing import Any
from typing import Callable
from urllib.parse import urlparse
import json
import os
import re
import sys
import urllib.error
import urllib.request


DEFAULT_SERVER_URL = "http://127.0.0.1:8080"
DEFAULT_TIMEOUT_SECONDS = 300.0

HttpRequestFn = Callable[
    [str, str, dict[str, Any] | None, dict[str, str], float],
    tuple[int, bytes],
]

_HARNESS_TOKEN_RE = re.compile(
    r'<meta\s+name=["\']rkllm-harness-token["\']\s+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)


class TonttuError(Exception):
    """Raised when a tonttu client operation fails."""


@dataclass
class ClientConfig:
    base_url: str = DEFAULT_SERVER_URL
    api_key: str | None = None
    model: str | None = None
    timeout: float = DEFAULT_TIMEOUT_SECONDS
    temperature: float | None = None
    max_tokens: int | None = None
    thinking: bool | None = None

    @classmethod
    def from_env(
        cls,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        thinking: bool | None = None,
        file_config: dict[str, Any] | None = None,
    ) -> "ClientConfig":
        cfg = file_config or {}
        cfg_url = str(cfg["url"]).strip() if cfg.get("url") else None
        cfg_key = str(cfg["api_key"]).strip() if cfg.get("api_key") else None
        cfg_model = str(cfg["model"]).strip() if cfg.get("model") else None

        resolved_url = (
            base_url
            or os.environ.get("RKLLM_URL")
            or os.environ.get("RKLLM_API_URL")
            or cfg_url
            or DEFAULT_SERVER_URL
        )
        resolved_key = (
            api_key
            if api_key is not None
            else (os.environ.get("RKLLM_API_KEY") or cfg_key or None)
        )
        resolved_model = (
            model
            if model is not None
            else (os.environ.get("RKLLM_MODEL") or cfg_model or None)
        )
        eff_timeout = timeout
        if eff_timeout is None and cfg.get("timeout") is not None:
            eff_timeout = float(cfg["timeout"])
        eff_temp = temperature
        if eff_temp is None and cfg.get("temperature") is not None:
            eff_temp = float(cfg["temperature"])
        eff_max_tokens = max_tokens
        if eff_max_tokens is None and cfg.get("max_tokens") is not None:
            eff_max_tokens = int(cfg["max_tokens"])
        eff_thinking = thinking
        if eff_thinking is None and isinstance(cfg.get("thinking"), bool):
            eff_thinking = cfg["thinking"]

        return cls(
            base_url=normalize_base_url(resolved_url),
            api_key=resolved_key.strip() if resolved_key and resolved_key.strip() else None,
            model=resolved_model.strip() if resolved_model and resolved_model.strip() else None,
            timeout=eff_timeout if eff_timeout is not None else DEFAULT_TIMEOUT_SECONDS,
            temperature=eff_temp,
            max_tokens=eff_max_tokens,
            thinking=eff_thinking,
        )


def normalize_base_url(url: str) -> str:
    """Normalize a server URL to its base origin/path without /v1/* suffixes."""
    cleaned = (url or "").strip().rstrip("/")
    if not cleaned:
        raise TonttuError("Server URL cannot be empty.")
    for suffix in ("/v1/chat/completions", "/v1/completions", "/v1/tools/fetch", "/v1"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].rstrip("/")
            break
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise TonttuError(f"Invalid server URL: {url!r}")
    return cleaned


_MAX_HTTP_RESPONSE_BYTES = 32 * 1024 * 1024
_LOOPBACK_HTTP_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class _SafeNoCrossOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old_p = urlparse(req.full_url)
        new_p = urlparse(newurl)
        if (
            new_p.scheme not in ("http", "https")
            or (old_p.scheme == "https" and new_p.scheme == "http")
            or old_p.scheme != new_p.scheme
            or old_p.netloc.lower() != new_p.netloc.lower()
        ):
            raise urllib.error.HTTPError(
                newurl,
                code,
                "Blocked cross-origin or insecure HTTP redirect.",
                headers,
                fp,
            )
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None:
            for hdr_map in (new_req.headers, new_req.unredirected_hdrs):
                for key in list(hdr_map.keys()):
                    if key.lower() in ("authorization", "x-rkllm-harness-token"):
                        del hdr_map[key]
        return new_req


def _warn_insecure_auth_url(url: str, headers: dict[str, str]) -> None:
    has_secret = any(
        k.lower() in ("authorization", "x-rkllm-harness-token") and str(v).strip()
        for k, v in headers.items()
    )
    if not has_secret:
        return
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme == "http" and host not in _LOOPBACK_HTTP_HOSTS:
        sys.stderr.write(
            f"[warn] Sending API credentials over unencrypted HTTP to '{p.netloc}'.\n"
        )


def default_http_request(
    method: str,
    url: str,
    payload: dict[str, Any] | None,
    headers: dict[str, str],
    timeout: float,
) -> tuple[int, bytes]:
    """Perform an HTTP request using Python stdlib urllib."""
    _warn_insecure_auth_url(url, headers)
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(_SafeNoCrossOriginRedirectHandler())
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = resp.read(_MAX_HTTP_RESPONSE_BYTES + 1)
            if len(data) > _MAX_HTTP_RESPONSE_BYTES:
                raise TonttuError(f"Response from {url} exceeded 32 MiB limit.")
            return int(resp.status), data
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read(1024 * 1024)
    except urllib.error.URLError as exc:
        raise TonttuError(f"Failed to connect to {url}: {exc.reason}") from exc
    except OSError as exc:
        raise TonttuError(f"Network error calling {url}: {exc}") from exc


def extract_error_detail(resp_bytes: bytes) -> str:
    """Extract a human-readable error message from an OpenAI/FastAPI JSON body."""
    raw = resp_bytes.decode("utf-8", errors="replace").strip()
    if not raw:
        return ""
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return raw[:400]
    if isinstance(parsed, dict):
        err = parsed.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if parsed.get("detail"):
            return str(parsed["detail"])
    return raw[:400]


def extract_chat_message(resp_json: dict[str, Any]) -> dict[str, Any]:
    """Return the first choice message dict from a /v1/chat/completions response."""
    choices = resp_json.get("choices")
    if not isinstance(choices, list) or not choices:
        raise TonttuError("Server returned no completion choices.")
    first = choices[0]
    if not isinstance(first, dict):
        raise TonttuError("Malformed completion choice in server response.")
    message = first.get("message")
    if not isinstance(message, dict):
        raise TonttuError("Missing message object in completion response.")
    return message


class RkllmHttpClient:
    """Lightweight HTTP client for rkllm serve endpoints."""

    def __init__(
        self,
        config: ClientConfig,
        *,
        http_request: HttpRequestFn | None = None,
    ) -> None:
        self.config = config
        self._http_request: HttpRequestFn = http_request or default_http_request
        self._harness_token: str | None = None

    def _base_headers(self, *, json_body: bool = True) -> dict[str, str]:
        headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": "tonttu-cli/0.1.0",
        }
        if json_body:
            headers["Content-Type"] = "application/json"
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.config.base_url}{path}"
        headers = self._base_headers(json_body=payload is not None)
        if extra_headers:
            headers.update(extra_headers)
        status, resp_bytes = self._http_request(
            method, url, payload, headers, self.config.timeout
        )
        if status < 200 or status >= 300:
            detail = extract_error_detail(resp_bytes)
            msg = f"HTTP {status} from {path}"
            if detail:
                msg = f"{msg}: {detail}"
            raise TonttuError(msg)
        try:
            data = json.loads(resp_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise TonttuError(f"Invalid JSON response from {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise TonttuError(f"Expected JSON object from {path}.")
        return data

    def chat_completions(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Call POST /v1/chat/completions."""
        payload: dict[str, Any] = {
            "messages": messages,
            "stream": False,
        }
        if self.config.model:
            payload["model"] = self.config.model
        eff_temp = temperature if temperature is not None else self.config.temperature
        if eff_temp is not None:
            payload["temperature"] = float(eff_temp)
        eff_max = max_tokens if max_tokens is not None else self.config.max_tokens
        if eff_max is not None and eff_max > 0:
            payload["max_tokens"] = int(eff_max)
        if self.config.thinking is not None:
            payload["enable_thinking"] = bool(self.config.thinking)
        if tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        if response_format is not None:
            payload["response_format"] = response_format
        return self._request_json("POST", "/v1/chat/completions", payload=payload)

    def get_harness_token(self, *, refresh: bool = False) -> str | None:
        """Fetch X-RKLLM-Harness-Token from the server root HTML if available."""
        if self._harness_token and not refresh:
            return self._harness_token
        url = f"{self.config.base_url}/"
        headers = {
            "Accept": "text/html",
            "User-Agent": "tonttu-cli/0.1.0",
        }
        status, resp_bytes = self._http_request(
            "GET", url, None, headers, self.config.timeout
        )
        if status < 200 or status >= 300:
            return None
        html_text = resp_bytes.decode("utf-8", errors="replace")
        match = _HARNESS_TOKEN_RE.search(html_text)
        if not match:
            return None
        self._harness_token = match.group(1).strip()
        return self._harness_token or None

    def _request_harness_tool(
        self,
        path: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Call a harness-authenticated tool endpoint (/v1/tools/*)."""
        extra_headers: dict[str, str] = {}
        if not self.config.api_key:
            token = self.get_harness_token()
            if token:
                extra_headers["X-RKLLM-Harness-Token"] = token

        try:
            return self._request_json(
                "POST",
                path,
                payload=payload,
                extra_headers=extra_headers,
            )
        except TonttuError as exc:
            if not self.config.api_key and "HTTP 401" in str(exc):
                refreshed = self.get_harness_token(refresh=True)
                if refreshed:
                    return self._request_json(
                        "POST",
                        path,
                        payload=payload,
                        extra_headers={"X-RKLLM-Harness-Token": refreshed},
                    )
            raise

    def web_fetch(
        self,
        url: str,
        *,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Call POST /v1/tools/fetch using API key or WebUI harness token."""
        payload: dict[str, Any] = {"url": url}
        if max_chars is not None and max_chars > 0:
            payload["max_chars"] = int(max_chars)
        return self._request_harness_tool("/v1/tools/fetch", payload)

    def pdf_extract(
        self,
        *,
        data_base64: str | None = None,
        url: str | None = None,
        start_page: int | None = None,
        end_page: int | None = None,
        max_chars: int | None = None,
        backend: str | None = None,
    ) -> dict[str, Any]:
        """Call POST /v1/tools/pdf using API key or WebUI harness token."""
        payload: dict[str, Any] = {}
        if data_base64 is not None:
            payload["data_base64"] = data_base64
        if url is not None:
            payload["url"] = url
        if start_page is not None:
            payload["start_page"] = int(start_page)
        if end_page is not None:
            payload["end_page"] = int(end_page)
        if max_chars is not None and max_chars > 0:
            payload["max_chars"] = int(max_chars)
        if backend is not None:
            payload["backend"] = backend
        return self._request_harness_tool("/v1/tools/pdf", payload)

    def health(self) -> dict[str, Any]:
        """Call GET /health."""
        return self._request_json("GET", "/health")

    def models(self) -> dict[str, Any]:
        """Call GET /v1/models."""
        return self._request_json("GET", "/v1/models")
