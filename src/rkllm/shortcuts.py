from collections import Counter
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from rkllm.bookmarks import _char_trigrams
from rkllm.bookmarks import _chmod_private_file
from rkllm.bookmarks import _cosine_counter
from rkllm.bookmarks import _ensure_private_dir
from rkllm.bookmarks import _tokenize
from rkllm.bookmarks import normalize_bookmark_tags
from typing import Any
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
import uuid


logger = logging.getLogger("rkllm.shortcuts")

DEFAULT_MAX_SHORTCUTS = 2000
DEFAULT_SHORTCUT_MIN_SCORE = 0.20

VALID_SHORTCUT_REQUIREMENTS = frozenset({"none", "text", "attachment", "image"})
VALID_SHORTCUT_CAPABILITIES = frozenset({"pyodide", "docs", "vision", "web_fetch"})

_UNSET = object()


def default_shortcuts_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "rkllm" / "shortcuts"


def normalize_shortcut_requirement(raw: str | None) -> str:
    norm = (raw or "").strip().lower()
    if norm in ("text", "input"):
        return "text"
    if norm in ("attachment", "file"):
        return "attachment"
    if norm in ("image", "photo"):
        return "image"
    return "none"


def normalize_shortcut_capability(raw: str | None) -> str | None:
    if raw is None:
        return None
    norm = str(raw).strip().lower()
    if norm in VALID_SHORTCUT_CAPABILITIES:
        return norm
    return None


@dataclass
class ServerShortcut:
    id: str
    title: str
    prompt: str
    requirement: str = "none"
    capability: str | None = None
    tags: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    use_count: int = 0

    def to_dict(self, *, score: float | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "prompt": self.prompt,
            "requirement": self.requirement,
            "capability": self.capability,
            "tags": list(self.tags),
            "created_at": round(self.created_at, 3),
            "updated_at": round(self.updated_at, 3),
            "use_count": int(self.use_count),
        }
        if score is not None:
            payload["score"] = round(float(score), 4)
        return payload


@dataclass
class ShortcutMatch:
    shortcut: ServerShortcut
    score: float

    def to_dict(self) -> dict[str, Any]:
        return self.shortcut.to_dict(score=self.score)


@dataclass
class _IndexedShortcut:
    shortcut: ServerShortcut
    title_tokens: set[str]
    tag_tokens: set[str]
    prompt_tokens: set[str]
    all_tokens: set[str]
    trigrams: Counter[str]
    trigram_norm: float
    search_blob: str


def _index_shortcut(sc: ServerShortcut) -> _IndexedShortcut:
    title_tokens = set(_tokenize(sc.title))
    tag_tokens = set(_tokenize(" ".join(sc.tags)))
    prompt_tokens = set(_tokenize(sc.prompt))
    all_tokens = title_tokens | tag_tokens | prompt_tokens
    combined = f"{sc.title} {' '.join(sc.tags)} {sc.prompt}"
    trigrams = _char_trigrams(combined)
    tri_norm = math.sqrt(sum(v * v for v in trigrams.values())) if trigrams else 0.0
    return _IndexedShortcut(
        shortcut=sc,
        title_tokens=title_tokens,
        tag_tokens=tag_tokens,
        prompt_tokens=prompt_tokens,
        all_tokens=all_tokens,
        trigrams=trigrams,
        trigram_norm=tri_norm,
        search_blob=combined.lower(),
    )


def _clean_title(raw: str | None) -> str:
    return re.sub(r"\s+", " ", (raw or "")).strip()[:160]


def _clean_prompt(raw: str | None) -> str:
    return (raw or "").strip()[:8000]


class ShortcutStore:
    """Shared SQLite-persisted server shortcut catalog with hybrid search."""

    def __init__(
        self,
        *,
        shortcuts_dir: str | Path | None = None,
        max_shortcuts: int = DEFAULT_MAX_SHORTCUTS,
        persist_to_disk: bool = True,
    ):
        self.shortcuts_dir: Path = (
            Path(os.path.expanduser(str(shortcuts_dir))).resolve()
            if shortcuts_dir
            else default_shortcuts_dir()
        )
        self.max_shortcuts = max(1, int(max_shortcuts))
        self.persist_to_disk = bool(persist_to_disk)

        self._lock = threading.RLock()
        self._items: dict[str, _IndexedShortcut] = {}
        self._db: sqlite3.Connection | None = None

        if self.persist_to_disk:
            self._init_db()
            self._load_from_disk()

    def _init_db(self) -> None:
        try:
            _ensure_private_dir(self.shortcuts_dir)
            db_path = self.shortcuts_dir / "shortcuts.db"
            conn = sqlite3.connect(str(db_path), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS shortcuts (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    requirement TEXT NOT NULL DEFAULT 'none',
                    capability TEXT,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    use_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.commit()
            for suffix in ("", "-wal", "-shm"):
                _chmod_private_file(self.shortcuts_dir / f"shortcuts.db{suffix}")
            self._db = conn
        except OSError:
            logger.warning(
                "Failed to initialize SQLite shortcuts.db in %s",
                self.shortcuts_dir,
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

    def _persist_locked(self, sc: ServerShortcut) -> None:
        if not self.persist_to_disk or self._db is None:
            return
        try:
            self._db.execute(
                """
                INSERT INTO shortcuts (
                    id, title, prompt, requirement, capability, tags_json,
                    created_at, updated_at, use_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    prompt=excluded.prompt,
                    requirement=excluded.requirement,
                    capability=excluded.capability,
                    tags_json=excluded.tags_json,
                    updated_at=excluded.updated_at,
                    use_count=excluded.use_count
                """,
                (
                    sc.id,
                    sc.title,
                    sc.prompt,
                    sc.requirement,
                    sc.capability,
                    json.dumps(sc.tags, ensure_ascii=False),
                    sc.created_at,
                    sc.updated_at,
                    sc.use_count,
                ),
            )
            self._db.commit()
        except sqlite3.Error:
            logger.warning(
                "Failed to persist shortcut '%s' to SQLite",
                sc.id,
                exc_info=True,
            )

    def _delete_locked(self, shortcut_id: str) -> None:
        if not self.persist_to_disk or self._db is None:
            return
        try:
            self._db.execute("DELETE FROM shortcuts WHERE id = ?", (shortcut_id,))
            self._db.commit()
        except sqlite3.Error:
            logger.warning(
                "Failed to delete shortcut '%s' from SQLite",
                shortcut_id,
                exc_info=True,
            )

    def _load_from_disk(self) -> None:
        if self._db is None:
            return
        try:
            rows = self._db.execute(
                "SELECT * FROM shortcuts ORDER BY updated_at DESC"
            ).fetchall()
        except sqlite3.Error:
            logger.warning("Failed to load shortcuts from SQLite", exc_info=True)
            return
        with self._lock:
            for row in rows:
                try:
                    title = _clean_title(str(row["title"]))
                    prompt = _clean_prompt(str(row["prompt"]))
                    if not title or not prompt:
                        continue
                    tags = json.loads(row["tags_json"] or "[]")
                    sc = ServerShortcut(
                        id=str(row["id"]),
                        title=title,
                        prompt=prompt,
                        requirement=normalize_shortcut_requirement(row["requirement"]),
                        capability=normalize_shortcut_capability(row["capability"]),
                        tags=normalize_bookmark_tags(tags),
                        created_at=float(row["created_at"]),
                        updated_at=float(row["updated_at"]),
                        use_count=int(row["use_count"] or 0),
                    )
                    self._items[sc.id] = _index_shortcut(sc)
                except Exception:
                    logger.warning("Skipping malformed shortcut row", exc_info=True)

    def count(self) -> int:
        with self._lock:
            return len(self._items)

    def get(self, shortcut_id: str) -> ServerShortcut | None:
        with self._lock:
            entry = self._items.get(shortcut_id)
            return entry.shortcut if entry is not None else None

    def list_all(self, *, limit: int = 200) -> list[ServerShortcut]:
        clamped = max(1, min(int(limit), self.max_shortcuts))
        with self._lock:
            items = [entry.shortcut for entry in self._items.values()]
        items.sort(key=lambda s: (s.updated_at, s.created_at), reverse=True)
        return items[:clamped]

    def create(
        self,
        *,
        title: str,
        prompt: str,
        requirement: str = "none",
        capability: str | None = None,
        tags: list[str] | str | None = None,
    ) -> ServerShortcut:
        clean_title = _clean_title(title)
        clean_prompt = _clean_prompt(prompt)
        if not clean_title:
            raise ValueError("Shortcut title must not be empty.")
        if not clean_prompt:
            raise ValueError("Shortcut prompt must not be empty.")
        clean_req = normalize_shortcut_requirement(requirement)
        clean_cap = normalize_shortcut_capability(capability)
        clean_tags = normalize_bookmark_tags(tags)
        now = time.time()

        with self._lock:
            if len(self._items) >= self.max_shortcuts:
                raise OverflowError(
                    f"Shortcut catalog is full ({self.max_shortcuts} shortcuts). Delete unused shortcuts first."
                )
            sc = ServerShortcut(
                id=f"sc_{uuid.uuid4().hex[:12]}",
                title=clean_title,
                prompt=clean_prompt,
                requirement=clean_req,
                capability=clean_cap,
                tags=clean_tags,
                created_at=now,
                updated_at=now,
                use_count=0,
            )
            self._items[sc.id] = _index_shortcut(sc)
            self._persist_locked(sc)
            return sc

    def update(
        self,
        shortcut_id: str,
        *,
        title: str | None = None,
        prompt: str | None = None,
        requirement: str | None = None,
        capability: Any = _UNSET,
        tags: list[str] | str | None = None,
    ) -> ServerShortcut | None:
        with self._lock:
            existing_entry = self._items.get(shortcut_id)
            if existing_entry is None:
                return None
            existing = existing_entry.shortcut
            next_title = _clean_title(title) if title is not None else existing.title
            if not next_title:
                raise ValueError("Shortcut title must not be empty.")
            next_prompt = (
                _clean_prompt(prompt) if prompt is not None else existing.prompt
            )
            if not next_prompt:
                raise ValueError("Shortcut prompt must not be empty.")
            next_req = (
                normalize_shortcut_requirement(requirement)
                if requirement is not None
                else existing.requirement
            )
            next_cap = (
                existing.capability
                if capability is _UNSET
                else normalize_shortcut_capability(capability)
            )
            next_tags = (
                normalize_bookmark_tags(tags)
                if tags is not None
                else list(existing.tags)
            )
            updated = ServerShortcut(
                id=existing.id,
                title=next_title,
                prompt=next_prompt,
                requirement=next_req,
                capability=next_cap,
                tags=next_tags,
                created_at=existing.created_at,
                updated_at=time.time(),
                use_count=existing.use_count,
            )
            self._items[updated.id] = _index_shortcut(updated)
            self._persist_locked(updated)
            return updated

    def delete(self, shortcut_id: str) -> bool:
        with self._lock:
            entry = self._items.pop(shortcut_id, None)
            if entry is None:
                return False
            self._delete_locked(shortcut_id)
            return True

    def record_use(self, shortcut_id: str) -> ServerShortcut | None:
        with self._lock:
            entry = self._items.get(shortcut_id)
            if entry is None:
                return None
            entry.shortcut.use_count += 1
            self._persist_locked(entry.shortcut)
            return entry.shortcut

    def search(
        self,
        query: str,
        *,
        limit: int = 50,
        min_score: float = DEFAULT_SHORTCUT_MIN_SCORE,
    ) -> list[ShortcutMatch]:
        """Hybrid BM25/prefix/trigram/substring search over shared catalog shortcuts."""
        clean_query = re.sub(r"\s+", " ", (query or "")).strip()[:400]
        if not clean_query:
            return []
        clamped_limit = max(1, min(int(limit), 200))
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

        matches: list[ShortcutMatch] = []
        for entry in entries:
            exact_phrase_bonus = 0.0
            if q_lower in entry.shortcut.title.lower():
                exact_phrase_bonus = 1.6
            elif q_lower in entry.search_blob:
                exact_phrase_bonus = 0.9

            lexical_num = 0.0
            matched_q_tokens = 0
            for qt in set(q_tokens):
                t_m = _field_token_match(qt, entry.title_tokens)
                g_m = _field_token_match(qt, entry.tag_tokens)
                p_m = _field_token_match(qt, entry.prompt_tokens)
                best_weighted = max(3.0 * t_m, 2.5 * g_m, 1.4 * p_m)
                if best_weighted > 0.0:
                    matched_q_tokens += 1
                    field_sum = 3.0 * t_m + 2.5 * g_m + 1.4 * p_m
                    lexical_num += idfs[qt] * (
                        best_weighted + 0.15 * (field_sum - best_weighted)
                    )

            lexical_score = (lexical_num / idf_denom) if q_tokens else 0.0
            if q_tokens and matched_q_tokens > 0:
                coverage = matched_q_tokens / len(set(q_tokens))
                lexical_score *= 0.65 + 0.35 * coverage

            tri_sim = _cosine_counter(
                q_trigrams, q_tri_norm, entry.trigrams, entry.trigram_norm
            )

            score = lexical_score + 0.85 * tri_sim + exact_phrase_bonus
            if exact_phrase_bonus == 0.0 and matched_q_tokens == 0 and tri_sim < 0.28:
                continue
            if score < min_score:
                continue

            score += min(0.08, 0.015 * math.log1p(max(0, entry.shortcut.use_count)))
            matches.append(ShortcutMatch(shortcut=entry.shortcut, score=score))

        matches.sort(
            key=lambda m: (m.score, m.shortcut.updated_at),
            reverse=True,
        )
        return matches[:clamped_limit]
