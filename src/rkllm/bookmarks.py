from collections import Counter
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from rkllm.web_fetch import validate_public_url_syntax
from rkllm.web_fetch import WebFetchError
from typing import Any
from urllib.parse import urlparse
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
import uuid


logger = logging.getLogger("rkllm.bookmarks")

DEFAULT_MAX_BOOKMARKS = 2000
DEFAULT_BOOKMARK_MIN_SCORE = 0.32

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "com",
        "de",
        "en",
        "fi",
        "for",
        "from",
        "home",
        "homepage",
        "how",
        "http",
        "https",
        "in",
        "info",
        "is",
        "it",
        "ja",
        "net",
        "of",
        "official",
        "on",
        "online",
        "or",
        "org",
        "page",
        "se",
        "service",
        "services",
        "site",
        "tai",
        "the",
        "to",
        "url",
        "web",
        "website",
        "with",
        "www",
    }
)
_GENERIC_HOST_LABELS = frozenset(
    {
        "app",
        "co",
        "com",
        "edu",
        "fi",
        "gov",
        "info",
        "io",
        "m",
        "mobile",
        "net",
        "org",
        "se",
        "uk",
        "web",
        "www",
    }
)


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _chmod_private_file(path: Path) -> None:
    try:
        if path.exists():
            os.chmod(path, 0o600)
    except OSError:
        pass


def default_bookmarks_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "rkllm" / "bookmarks"


def normalize_bookmark_tags(tags: list[str] | str | None) -> list[str]:
    if tags is None:
        return []
    raw_items: list[str]
    if isinstance(tags, str):
        raw_items = re.split(r"[,;\n]+", tags)
    elif isinstance(tags, list):
        raw_items = [str(t) for t in tags]
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        clean = re.sub(r"\s+", " ", item).strip()
        if not clean:
            continue
        clean = clean[:48]
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            out.append(clean)
        if len(out) >= 24:
            break
    return out


def normalize_bookmark_url(url: str) -> str:
    """Validate and canonicalize a public HTTP(S) bookmark URL."""
    canonical = validate_public_url_syntax(url)
    # Strip trailing slash on bare root path or leave canonical path intact
    parsed = urlparse(canonical)
    path = parsed.path or ""
    if path == "/":
        path = ""
    elif path.endswith("/") and len(path) > 1:
        path = path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    netloc = parsed.netloc
    return f"{parsed.scheme}://{netloc}{path}{query}"


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall((text or "").lower()):
        if len(raw) < 2 or raw in _STOPWORDS:
            continue
        tokens.append(raw)
    return tokens


def _char_trigrams(text: str) -> Counter[str]:
    norm = re.sub(r"\s+", " ", (text or "").lower()).strip()
    if len(norm) < 3:
        return Counter()
    padded = f" {norm} "
    counts: Counter[str] = Counter()
    for i in range(len(padded) - 2):
        tri = padded[i : i + 3]
        if tri.strip():
            counts[tri] += 1
    return counts


def _cosine_counter(
    a: Counter[str], norm_a: float, b: Counter[str], norm_b: float
) -> float:
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = sum(val * b[k] for k, val in a.items() if k in b)
    if dot <= 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _extract_host_info(url: str) -> tuple[str, set[str], list[str]]:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    bare_host = host[4:] if host.startswith("www.") else host
    labels = [
        lbl
        for lbl in bare_host.split(".")
        if len(lbl) >= 2 and lbl not in _GENERIC_HOST_LABELS
    ]
    path_tokens = _tokenize(
        f"{bare_host.replace('.', ' ')} {parsed.path} {parsed.query}"
    )
    return bare_host, set(labels), path_tokens


@dataclass
class Bookmark:
    id: str
    url: str
    title: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    use_count: int = 0

    def to_dict(self, *, score: float | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "url": self.url,
            "title": self.title,
            "description": self.description,
            "tags": list(self.tags),
            "created_at": round(self.created_at, 3),
            "updated_at": round(self.updated_at, 3),
            "use_count": int(self.use_count),
        }
        if score is not None:
            payload["score"] = round(float(score), 4)
        return payload


@dataclass
class BookmarkMatch:
    bookmark: Bookmark
    score: float

    def to_dict(self) -> dict[str, Any]:
        return self.bookmark.to_dict(score=self.score)


@dataclass
class _IndexedBookmark:
    bookmark: Bookmark
    bare_host: str
    domain_labels: set[str]
    title_tokens: set[str]
    tag_tokens: set[str]
    url_tokens: set[str]
    desc_tokens: set[str]
    all_tokens: set[str]
    trigrams: Counter[str]
    trigram_norm: float


def _index_bookmark(bm: Bookmark) -> _IndexedBookmark:
    bare_host, domain_labels, url_tokens_list = _extract_host_info(bm.url)
    title_tokens = set(_tokenize(bm.title))
    tag_tokens = set(_tokenize(" ".join(bm.tags)))
    url_tokens = set(url_tokens_list)
    desc_tokens = set(_tokenize(bm.description))
    all_tokens = title_tokens | tag_tokens | url_tokens | desc_tokens
    combined = f"{bm.title} {' '.join(bm.tags)} {bare_host} {bm.description}"
    trigrams = _char_trigrams(combined)
    tri_norm = math.sqrt(sum(v * v for v in trigrams.values())) if trigrams else 0.0
    return _IndexedBookmark(
        bookmark=bm,
        bare_host=bare_host,
        domain_labels=domain_labels,
        title_tokens=title_tokens,
        tag_tokens=tag_tokens,
        url_tokens=url_tokens,
        desc_tokens=desc_tokens,
        all_tokens=all_tokens,
        trigrams=trigrams,
        trigram_norm=tri_norm,
    )


class BookmarkStore:
    """Shared SQLite-persisted server bookmark store with hybrid RAG-like retrieval."""

    def __init__(
        self,
        *,
        bookmarks_dir: str | Path | None = None,
        max_bookmarks: int = DEFAULT_MAX_BOOKMARKS,
        persist_to_disk: bool = True,
    ):
        self.bookmarks_dir: Path = (
            Path(os.path.expanduser(str(bookmarks_dir))).resolve()
            if bookmarks_dir
            else default_bookmarks_dir()
        )
        self.max_bookmarks = max(1, int(max_bookmarks))
        self.persist_to_disk = bool(persist_to_disk)

        self._lock = threading.RLock()
        self._items: dict[str, _IndexedBookmark] = {}
        self._by_url: dict[str, str] = {}
        self._db: sqlite3.Connection | None = None

        if self.persist_to_disk:
            self._init_db()
            self._load_from_disk()

    def _init_db(self) -> None:
        try:
            _ensure_private_dir(self.bookmarks_dir)
            db_path = self.bookmarks_dir / "bookmarks.db"
            conn = sqlite3.connect(str(db_path), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bookmarks (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    use_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.commit()
            for suffix in ("", "-wal", "-shm"):
                _chmod_private_file(self.bookmarks_dir / f"bookmarks.db{suffix}")
            self._db = conn
        except OSError:
            logger.warning(
                "Failed to initialize SQLite bookmarks.db in %s",
                self.bookmarks_dir,
                exc_info=True,
            )
            self._db = None

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                try:
                    self._db.close()
                except Exception:
                    pass
                self._db = None

    def _persist_locked(self, bm: Bookmark) -> None:
        if not self.persist_to_disk or self._db is None:
            return
        try:
            self._db.execute(
                """
                INSERT INTO bookmarks (
                    id, url, title, description, tags_json,
                    created_at, updated_at, use_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    url=excluded.url,
                    title=excluded.title,
                    description=excluded.description,
                    tags_json=excluded.tags_json,
                    updated_at=excluded.updated_at,
                    use_count=excluded.use_count
                """,
                (
                    bm.id,
                    bm.url,
                    bm.title,
                    bm.description,
                    json.dumps(bm.tags, ensure_ascii=False),
                    bm.created_at,
                    bm.updated_at,
                    bm.use_count,
                ),
            )
            self._db.commit()
        except sqlite3.Error:
            logger.warning(
                "Failed to persist bookmark '%s' to SQLite",
                bm.id,
                exc_info=True,
            )

    def _delete_locked(self, bookmark_id: str) -> None:
        if not self.persist_to_disk or self._db is None:
            return
        try:
            self._db.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))
            self._db.commit()
        except sqlite3.Error:
            logger.warning(
                "Failed to delete bookmark '%s' from SQLite",
                bookmark_id,
                exc_info=True,
            )

    def _load_from_disk(self) -> None:
        if self._db is None:
            return
        try:
            rows = self._db.execute(
                "SELECT * FROM bookmarks ORDER BY updated_at DESC"
            ).fetchall()
        except sqlite3.Error:
            logger.warning("Failed to load bookmarks from SQLite", exc_info=True)
            return
        with self._lock:
            for row in rows:
                try:
                    canonical_url = normalize_bookmark_url(str(row["url"]))
                    tags = json.loads(row["tags_json"] or "[]")
                    bm = Bookmark(
                        id=str(row["id"]),
                        url=canonical_url,
                        title=str(row["title"]),
                        description=str(row["description"] or ""),
                        tags=normalize_bookmark_tags(tags),
                        created_at=float(row["created_at"]),
                        updated_at=float(row["updated_at"]),
                        use_count=int(row["use_count"] or 0),
                    )
                    self._items[bm.id] = _index_bookmark(bm)
                    self._by_url[bm.url] = bm.id
                except Exception:
                    logger.warning("Skipping malformed bookmark row", exc_info=True)

    def count(self) -> int:
        with self._lock:
            return len(self._items)

    def allowed_hosts(self) -> frozenset[str]:
        """Return normalized bare hostnames (without leading 'www.') of all saved bookmarks."""
        with self._lock:
            return frozenset(
                entry.bare_host for entry in self._items.values() if entry.bare_host
            )

    def is_url_allowed(self, url: str) -> bool:
        """Return True iff *url* is a valid public HTTP(S) URL whose host matches a saved bookmark."""
        try:
            canonical = validate_public_url_syntax(url)
        except WebFetchError:
            return False
        host = (urlparse(canonical).hostname or "").lower().rstrip(".")
        bare = host[4:] if host.startswith("www.") else host
        if not bare:
            return False
        return bare in self.allowed_hosts()

    def get(self, bookmark_id: str) -> Bookmark | None:
        with self._lock:
            entry = self._items.get(bookmark_id)
            return entry.bookmark if entry is not None else None

    def get_by_url(self, url: str) -> Bookmark | None:
        try:
            canonical = normalize_bookmark_url(url)
        except WebFetchError:
            return None
        with self._lock:
            bid = self._by_url.get(canonical)
            if not bid:
                return None
            entry = self._items.get(bid)
            return entry.bookmark if entry is not None else None

    def list_all(self, *, limit: int = 200) -> list[Bookmark]:
        clamped = max(1, min(int(limit), self.max_bookmarks))
        with self._lock:
            items = [entry.bookmark for entry in self._items.values()]
        items.sort(key=lambda b: (b.updated_at, b.created_at), reverse=True)
        return items[:clamped]

    def upsert(
        self,
        *,
        url: str,
        title: str,
        description: str = "",
        tags: list[str] | str | None = None,
    ) -> tuple[Bookmark, bool]:
        """Create or update a shared bookmark by canonical URL. Returns (bookmark, created)."""
        canonical_url = normalize_bookmark_url(url)
        clean_title = re.sub(r"\s+", " ", (title or "")).strip()[:160]
        if not clean_title:
            host = (urlparse(canonical_url).hostname or canonical_url).lower()
            clean_title = host[4:] if host.startswith("www.") else host
        clean_desc = re.sub(r"\s+", " ", (description or "")).strip()[:1000]
        clean_tags = normalize_bookmark_tags(tags)
        now = time.time()

        with self._lock:
            existing_id = self._by_url.get(canonical_url)
            if existing_id and existing_id in self._items:
                existing = self._items[existing_id].bookmark
                updated = Bookmark(
                    id=existing.id,
                    url=canonical_url,
                    title=clean_title,
                    description=clean_desc,
                    tags=clean_tags,
                    created_at=existing.created_at,
                    updated_at=now,
                    use_count=existing.use_count,
                )
                self._items[updated.id] = _index_bookmark(updated)
                self._persist_locked(updated)
                return updated, False

            if len(self._items) >= self.max_bookmarks:
                raise ValueError(
                    f"Bookmark store is full ({self.max_bookmarks} bookmarks). Delete unused bookmarks first."
                )

            bm = Bookmark(
                id=f"bm_{uuid.uuid4().hex[:12]}",
                url=canonical_url,
                title=clean_title,
                description=clean_desc,
                tags=clean_tags,
                created_at=now,
                updated_at=now,
                use_count=0,
            )
            self._items[bm.id] = _index_bookmark(bm)
            self._by_url[bm.url] = bm.id
            self._persist_locked(bm)
            return bm, True

    def update(
        self,
        bookmark_id: str,
        *,
        url: str | None = None,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | str | None = None,
    ) -> Bookmark | None:
        with self._lock:
            existing_entry = self._items.get(bookmark_id)
            if existing_entry is None:
                return None
            existing = existing_entry.bookmark
            next_url = normalize_bookmark_url(url) if url is not None else existing.url
            if next_url != existing.url:
                conflict_id = self._by_url.get(next_url)
                if conflict_id and conflict_id != bookmark_id:
                    raise ValueError(
                        f"A bookmark for '{next_url}' already exists (id: {conflict_id})."
                    )
            next_title = (
                re.sub(r"\s+", " ", title).strip()[:160]
                if title is not None
                else existing.title
            )
            if not next_title:
                next_title = existing.title
            next_desc = (
                re.sub(r"\s+", " ", description).strip()[:1000]
                if description is not None
                else existing.description
            )
            next_tags = (
                normalize_bookmark_tags(tags)
                if tags is not None
                else list(existing.tags)
            )
            updated = Bookmark(
                id=existing.id,
                url=next_url,
                title=next_title,
                description=next_desc,
                tags=next_tags,
                created_at=existing.created_at,
                updated_at=time.time(),
                use_count=existing.use_count,
            )
            if existing.url != updated.url:
                self._by_url.pop(existing.url, None)
                self._by_url[updated.url] = updated.id
            self._items[updated.id] = _index_bookmark(updated)
            self._persist_locked(updated)
            return updated

    def delete(self, bookmark_id: str) -> bool:
        with self._lock:
            entry = self._items.pop(bookmark_id, None)
            if entry is None:
                return False
            if self._by_url.get(entry.bookmark.url) == bookmark_id:
                self._by_url.pop(entry.bookmark.url, None)
            self._delete_locked(bookmark_id)
            return True

    def record_use(self, bookmark_ids: list[str]) -> None:
        if not bookmark_ids:
            return
        with self._lock:
            for bid in bookmark_ids:
                entry = self._items.get(bid)
                if entry is None:
                    continue
                entry.bookmark.use_count += 1
                self._persist_locked(entry.bookmark)

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        min_score: float = DEFAULT_BOOKMARK_MIN_SCORE,
    ) -> list[BookmarkMatch]:
        """Hybrid RAG-like search over shared bookmarks (BM25 + prefix + char-trigram + host match)."""
        clean_query = re.sub(r"\s+", " ", (query or "")).strip()[:400]
        if not clean_query:
            return []
        clamped_limit = max(1, min(int(limit), 50))
        q_lower = clean_query.lower()
        q_tokens = _tokenize(clean_query)
        unique_q_tokens = list(dict.fromkeys(q_tokens))[:32]
        q_tokens = [t for t in q_tokens if t in set(unique_q_tokens)]
        q_trigrams = _char_trigrams(clean_query)
        q_tri_norm = (
            math.sqrt(sum(v * v for v in q_trigrams.values())) if q_trigrams else 0.0
        )

        with self._lock:
            entries = list(self._items.values())

        if not entries:
            return []

        n_docs = len(entries)
        df: dict[str, int] = {}
        for qt in set(q_tokens):
            count = 0
            for entry in entries:
                if qt in entry.all_tokens:
                    count += 1
                elif len(qt) >= 3 and any(
                    (ft.startswith(qt) or (len(ft) >= 3 and qt.startswith(ft)))
                    for ft in entry.all_tokens
                ):
                    count += 1
            df[qt] = count

        idfs = {
            qt: math.log(1.0 + (n_docs + 1.0) / (df.get(qt, 0) + 1.0))
            for qt in set(q_tokens)
        }
        idf_denom = sum(idfs.values()) + 0.5

        def _field_token_match(qt: str, field_tokens: set[str]) -> float:
            if qt in field_tokens:
                return 1.0
            if len(qt) >= 3:
                for ft in field_tokens:
                    if len(ft) >= 3 and (ft.startswith(qt) or qt.startswith(ft)):
                        return 0.72
            return 0.0

        matches: list[BookmarkMatch] = []
        for entry in entries:
            host_bonus = 0.0
            if entry.bare_host and entry.bare_host in q_lower:
                host_bonus = 2.4
            elif any(qt in entry.domain_labels for qt in q_tokens):
                host_bonus = 1.25

            lexical_num = 0.0
            matched_q_tokens = 0
            matched_primary_tokens = 0
            for qt in set(q_tokens):
                t_m = _field_token_match(qt, entry.title_tokens)
                g_m = _field_token_match(qt, entry.tag_tokens)
                u_m = _field_token_match(qt, entry.url_tokens)
                d_m = _field_token_match(qt, entry.desc_tokens)
                if max(t_m, g_m, u_m) > 0.0:
                    matched_primary_tokens += 1
                best_weighted = max(3.0 * t_m, 2.6 * g_m, 2.0 * u_m, 1.4 * d_m)
                if best_weighted > 0.0:
                    matched_q_tokens += 1
                    # Bonus when token appears across multiple fields
                    field_sum = 3.0 * t_m + 2.6 * g_m + 2.0 * u_m + 1.4 * d_m
                    lexical_num += idfs[qt] * (
                        best_weighted + 0.15 * (field_sum - best_weighted)
                    )

            coverage = (
                (matched_q_tokens / len(set(q_tokens))) if q_tokens else 0.0
            )
            lexical_score = (lexical_num / idf_denom) if q_tokens else 0.0
            if q_tokens and matched_q_tokens > 0:
                lexical_score *= 0.55 + 0.45 * coverage

            tri_sim = _cosine_counter(
                q_trigrams, q_tri_norm, entry.trigrams, entry.trigram_norm
            )

            # Avoid weak description-only false positives on multi-token queries
            # (e.g. a shared country adjective like "Finnish" in a description).
            if (
                host_bonus == 0.0
                and matched_primary_tokens == 0
                and len(set(q_tokens)) >= 2
                and coverage < 0.5
                and tri_sim < 0.35
            ):
                continue

            # Require either some lexical/host signal or decent trigram similarity
            score = lexical_score + 0.85 * tri_sim + host_bonus
            if host_bonus == 0.0 and matched_q_tokens == 0 and tri_sim < 0.28:
                continue
            if score < min_score:
                continue

            # Subtle tie-breaker for frequently used bookmarks once relevance threshold is met
            score += min(0.08, 0.015 * math.log1p(max(0, entry.bookmark.use_count)))
            matches.append(BookmarkMatch(bookmark=entry.bookmark, score=score))

        matches.sort(
            key=lambda m: (m.score, m.bookmark.updated_at),
            reverse=True,
        )
        return matches[:clamped_limit]
