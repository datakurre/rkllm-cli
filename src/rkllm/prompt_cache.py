from dataclasses import dataclass
from pathlib import Path
from typing import Any
import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid


logger = logging.getLogger("rkllm.prompt_cache")

DEFAULT_PROMPT_CACHE_MAX_BYTES = 1024 * 1024 * 1024  # 1 GiB
DEFAULT_PROMPT_CACHE_MIN_CHARS = 1024
DEFAULT_PROMPT_CACHE_MIN_DELTA_CHARS = 1024
_INDEX_FILENAME = "index.json"
_INDEX_VERSION = 1
_CACHE_FILE_NAME_RE = re.compile(r"^[a-f0-9]{32}\.bin$")


class PromptCacheQuotaError(ValueError):
    """Raised when a pinned prompt cache entry cannot fit within the cache quota."""


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass

# Suffixes appended at the end of a prompt for assistant generation that
# diverge on the next turn (e.g. Qwen3/Qwen3.5 `<think>\n\n</think>\n\n`).
_VOLATILE_GENERATION_SUFFIXES = (
    "<think>\n\n</think>\n\n",
    "<think>\n",
)


def default_prompt_cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "rkllm" / "prompt_cache"


def normalize_reusable_prefix(prompt: str) -> str:
    """Strip volatile end-of-prompt generation suffixes that differ on follow-up turns."""
    for suffix in _VOLATILE_GENERATION_SUFFIXES:
        if prompt.endswith(suffix):
            return prompt[: -len(suffix)]
    return prompt


def common_prefix_len(a: str, b: str) -> int:
    """Return the length of the longest common prefix of two strings."""
    limit = min(len(a), len(b))
    if limit == 0:
        return 0
    if a[:limit] == b[:limit]:
        return limit
    # Binary search on slices for fast LCP over long prompts in pure Python.
    lo = 0
    hi = limit
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if a[:mid] == b[:mid]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def compute_model_cache_key(
    *,
    model_path: str,
    model_name: str,
    chat_template: str,
    max_context_len: int,
    lora_model_path: str | None = None,
) -> str:
    """Build a stable compatibility fingerprint for prompt cache files."""
    p = Path(model_path)
    size_tag = ""
    mtime_tag = ""
    try:
        st = p.stat()
        size_tag = str(st.st_size)
        mtime_tag = str(st.st_mtime_ns)
    except OSError:
        pass
    parts = [
        p.name or model_name,
        size_tag,
        mtime_tag,
        chat_template,
        str(max_context_len),
        Path(lora_model_path).name if lora_model_path else "",
    ]
    return hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()[:24]


def _prompt_cache_id(model_key: str, reusable_prefix: str) -> str:
    h = hashlib.sha256()
    h.update(model_key.encode("utf-8"))
    h.update(b"\x00")
    h.update(reusable_prefix.encode("utf-8"))
    return h.hexdigest()[:32]


@dataclass
class PromptCacheEntry:
    cache_id: str
    model_key: str
    model_name: str
    chat_template: str
    max_context_len: int
    file_name: str
    prefix_text: str
    prefix_sha256: str
    prefix_chars: int
    full_prompt_chars: int
    size_bytes: int
    created_at: float
    last_used_at: float
    hits: int = 0
    label: str | None = None
    prompt_cache_key: str | None = None
    pinned: bool = False
    prompt_tokens: int = 0

    def to_index_dict(self) -> dict[str, Any]:
        return {
            "cache_id": self.cache_id,
            "model_key": self.model_key,
            "model_name": self.model_name,
            "chat_template": self.chat_template,
            "max_context_len": self.max_context_len,
            "file_name": self.file_name,
            "prefix_text": self.prefix_text,
            "prefix_sha256": self.prefix_sha256,
            "prefix_chars": self.prefix_chars,
            "full_prompt_chars": self.full_prompt_chars,
            "size_bytes": self.size_bytes,
            "created_at": self.created_at,
            "last_used_at": self.last_used_at,
            "hits": self.hits,
            "label": self.label,
            "prompt_cache_key": self.prompt_cache_key,
            "pinned": self.pinned,
            "prompt_tokens": self.prompt_tokens,
        }

    def to_public_dict(
        self, cache_dir: Path, *, include_paths: bool = False
    ) -> dict[str, Any]:
        preview = self.prefix_text[:160].replace("\n", "\\n")
        if len(self.prefix_text) > 160:
            preview += "..."
        data: dict[str, Any] = {
            "cache_id": self.cache_id,
            "model_key": self.model_key,
            "model_name": self.model_name,
            "chat_template": self.chat_template,
            "max_context_len": self.max_context_len,
            "prefix_sha256": self.prefix_sha256,
            "prefix_chars": self.prefix_chars,
            "prefix_preview": preview,
            "size_bytes": self.size_bytes,
            "created_at": round(self.created_at, 3),
            "last_used_at": round(self.last_used_at, 3),
            "hits": self.hits,
            "label": self.label,
            "prompt_cache_key": self.prompt_cache_key,
            "pinned": self.pinned,
            "prompt_tokens": self.prompt_tokens,
        }
        if include_paths:
            data["path"] = str(cache_dir / self.file_name)
        return data

    @classmethod
    def from_index_dict(cls, data: dict[str, Any]) -> "PromptCacheEntry | None":
        try:
            prefix_text = str(data["prefix_text"])
            return cls(
                cache_id=str(data["cache_id"]),
                model_key=str(data["model_key"]),
                model_name=str(data.get("model_name") or ""),
                chat_template=str(data.get("chat_template") or ""),
                max_context_len=int(data.get("max_context_len") or 0),
                file_name=str(data["file_name"]),
                prefix_text=prefix_text,
                prefix_sha256=str(
                    data.get("prefix_sha256")
                    or hashlib.sha256(prefix_text.encode("utf-8")).hexdigest()
                ),
                prefix_chars=int(data.get("prefix_chars") or len(prefix_text)),
                full_prompt_chars=int(
                    data.get("full_prompt_chars") or len(prefix_text)
                ),
                size_bytes=int(data.get("size_bytes") or 0),
                created_at=float(data.get("created_at") or 0.0),
                last_used_at=float(data.get("last_used_at") or 0.0),
                hits=int(data.get("hits") or 0),
                label=data.get("label"),
                prompt_cache_key=data.get("prompt_cache_key"),
                pinned=bool(data.get("pinned", False)),
                prompt_tokens=int(data.get("prompt_tokens") or 0),
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass
class PromptCacheMatch:
    entry: PromptCacheEntry
    path: Path
    matched_chars: int


class PromptCacheManager:
    """Bounded LRU on-disk manager for RKLLM `.bin` prompt cache files.

    Tracks saved prompt prefixes per `(model_key, prefix_text)` in an atomic
    `index.json` file, matches incoming prompts against the longest compatible
    prefix, and evicts oldest unpinned entries to stay within `max_cache_bytes`.
    """

    def __init__(
        self,
        cache_dir: Path | str | None = None,
        *,
        max_cache_bytes: int = DEFAULT_PROMPT_CACHE_MAX_BYTES,
        min_chars: int = DEFAULT_PROMPT_CACHE_MIN_CHARS,
        min_delta_chars: int = DEFAULT_PROMPT_CACHE_MIN_DELTA_CHARS,
    ):
        self.cache_dir = (
            Path(os.path.expanduser(str(cache_dir))).resolve()
            if cache_dir
            else default_prompt_cache_dir()
        )
        self.max_cache_bytes = max(1, int(max_cache_bytes))
        self.min_chars = max(0, int(min_chars))
        self.min_delta_chars = max(0, int(min_delta_chars))
        self._lock = threading.Lock()
        self._entries: dict[str, PromptCacheEntry] = {}
        self._loaded = False
        self._writable_checked = False
        self._writable = True

        self._hits = 0
        self._misses = 0
        self._saves = 0
        self._evictions = 0

    @property
    def index_path(self) -> Path:
        return self.cache_dir / _INDEX_FILENAME

    def _ensure_loaded_locked(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        idx = self.index_path
        if not idx.is_file():
            return
        try:
            raw = json.loads(idx.read_text(encoding="utf-8"))
        except Exception:
            logger.warning(
                "Failed to read prompt cache index %s; starting empty.",
                idx,
                exc_info=True,
            )
            return
        entries_raw = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(entries_raw, list):
            return
        dirty = False
        for item in entries_raw:
            if not isinstance(item, dict):
                dirty = True
                continue
            entry = PromptCacheEntry.from_index_dict(item)
            if entry is None or not _CACHE_FILE_NAME_RE.match(entry.file_name):
                dirty = True
                continue
            bin_path = self.cache_dir / entry.file_name
            try:
                st = bin_path.stat()
            except OSError:
                dirty = True
                continue
            if not bin_path.is_file() or st.st_size <= 0:
                dirty = True
                continue
            entry.size_bytes = st.st_size
            self._entries[entry.cache_id] = entry
        if dirty:
            self._persist_index_locked()

    def _persist_index_locked(self) -> None:
        try:
            _ensure_private_dir(self.cache_dir)
            payload = {
                "version": _INDEX_VERSION,
                "entries": [e.to_index_dict() for e in self._entries.values()],
            }
            tmp = self.cache_dir / f".{_INDEX_FILENAME}.{uuid.uuid4().hex[:8]}.tmp"
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.index_path)
        except OSError:
            logger.warning(
                "Failed to write prompt cache index %s",
                self.index_path,
                exc_info=True,
            )

    def ensure_writable(self) -> bool:
        with self._lock:
            if self._writable_checked:
                return self._writable
            self._writable_checked = True
            try:
                _ensure_private_dir(self.cache_dir)
                probe = self.cache_dir / f".write-probe-{uuid.uuid4().hex[:8]}.tmp"
                probe.write_bytes(b"")
                probe.unlink(missing_ok=True)
                self._writable = True
            except OSError:
                logger.warning(
                    "Prompt cache directory %s is not writable; disabling disk saves.",
                    self.cache_dir,
                    exc_info=True,
                )
                self._writable = False
            return self._writable

    def make_temp_save_path(self) -> Path | None:
        if not self.ensure_writable():
            return None
        return self.cache_dir / f".save-{uuid.uuid4().hex[:16]}.tmp"

    def find_best_match(
        self,
        *,
        model_key: str,
        prompt: str,
        prompt_cache_key: str | None = None,
        allow_partial_prefix: bool = False,
        min_partial_chars: int | None = None,
    ) -> PromptCacheMatch | None:
        """Find the best cached `.bin` entry compatible with `prompt`.

        By default requires `prompt` to start with the entry's `reusable_prefix`
        so it is safe for linear-attention / hybrid models (where recurrent
        state cannot be rolled backward). When `allow_partial_prefix=True`
        (standard full-attention models), also considers entries whose shared
        prefix meets `min_partial_chars`.
        """
        if not prompt:
            return None
        min_partial = (
            self.min_chars if min_partial_chars is None else max(1, min_partial_chars)
        )
        with self._lock:
            self._ensure_loaded_locked()
            best_entry: PromptCacheEntry | None = None
            best_score: tuple[int, int, int, float] | None = None

            stale_ids: list[str] = []
            for entry in self._entries.values():
                if entry.model_key != model_key:
                    continue
                bin_path = self.cache_dir / entry.file_name
                if not bin_path.is_file():
                    stale_ids.append(entry.cache_id)
                    continue

                exact_prefix = prompt.startswith(entry.prefix_text)
                if exact_prefix:
                    matched = len(entry.prefix_text)
                elif allow_partial_prefix:
                    matched = common_prefix_len(entry.prefix_text, prompt)
                    if matched < min_partial:
                        continue
                else:
                    continue

                key_bonus = (
                    1
                    if (prompt_cache_key and entry.prompt_cache_key == prompt_cache_key)
                    else 0
                )
                score = (
                    matched,
                    1 if exact_prefix else 0,
                    key_bonus,
                    entry.last_used_at,
                )
                if best_score is None or score > best_score:
                    best_score = score
                    best_entry = entry

            if stale_ids:
                for cid in stale_ids:
                    self._entries.pop(cid, None)
                self._persist_index_locked()

            if best_entry is None or best_score is None:
                return None

            return PromptCacheMatch(
                entry=best_entry,
                path=self.cache_dir / best_entry.file_name,
                matched_chars=best_score[0],
            )

    def record_hit(self, cache_id: str) -> None:
        with self._lock:
            self._ensure_loaded_locked()
            self._hits += 1
            entry = self._entries.get(cache_id)
            if entry is not None:
                entry.hits += 1
                entry.last_used_at = time.time()
                self._persist_index_locked()

    def record_miss(self) -> None:
        with self._lock:
            self._misses += 1

    def should_auto_save(
        self,
        *,
        model_key: str,
        prompt: str,
        matched: PromptCacheMatch | None = None,
        prompt_cache_key: str | None = None,
    ) -> bool:
        """Decide whether a request should save a new prompt cache snapshot inline."""
        reusable = normalize_reusable_prefix(prompt)
        if len(reusable) < self.min_chars:
            return False
        if matched is not None:
            if (len(reusable) - matched.matched_chars) < self.min_delta_chars:
                return False
        with self._lock:
            self._ensure_loaded_locked()
            cid = _prompt_cache_id(model_key, reusable)
            existing = self._entries.get(cid)
            if existing is not None and (self.cache_dir / existing.file_name).is_file():
                # Update cache key tag if missing, but avoid rewriting identical bytes.
                if prompt_cache_key and not existing.prompt_cache_key:
                    existing.prompt_cache_key = prompt_cache_key
                    self._persist_index_locked()
                return False
        return True

    def commit_saved_file(
        self,
        temp_path: Path,
        *,
        model_key: str,
        model_name: str,
        chat_template: str,
        max_context_len: int,
        prompt: str,
        label: str | None = None,
        prompt_cache_key: str | None = None,
        pinned: bool = False,
        prompt_tokens: int = 0,
    ) -> PromptCacheEntry | None:
        """Atomically move `temp_path` into the managed cache and enforce LRU quota."""
        try:
            st = temp_path.stat()
        except OSError:
            return None
        if not temp_path.is_file() or st.st_size <= 0:
            temp_path.unlink(missing_ok=True)
            return None

        reusable = normalize_reusable_prefix(prompt)
        cache_id = _prompt_cache_id(model_key, reusable)
        file_name = f"{cache_id}.bin"
        final_path = self.cache_dir / file_name
        now = time.time()

        with self._lock:
            self._ensure_loaded_locked()
            existing_pre = self._entries.get(cache_id)
            will_pin = pinned or (existing_pre.pinned if existing_pre else False)
            pinned_others = sum(
                e.size_bytes
                for cid, e in self._entries.items()
                if cid != cache_id and e.pinned
            )
            if st.st_size > self.max_cache_bytes or (
                will_pin and pinned_others + st.st_size > self.max_cache_bytes
            ):
                temp_path.unlink(missing_ok=True)
                if pinned:
                    raise PromptCacheQuotaError(
                        "Prompt cache entry does not fit within the prompt cache "
                        f"quota ({self.max_cache_bytes} bytes) even after evicting "
                        "all unpinned entries."
                    )
                return None
            try:
                _ensure_private_dir(self.cache_dir)
                os.replace(temp_path, final_path)
                try:
                    os.chmod(final_path, 0o600)
                except OSError:
                    pass
            except OSError:
                temp_path.unlink(missing_ok=True)
                logger.warning(
                    "Failed to commit prompt cache file %s -> %s",
                    temp_path,
                    final_path,
                    exc_info=True,
                )
                return None

            # If saving an auto (unpinned) entry with a prompt_cache_key, supersede
            # older unpinned entries for the same (model_key, prompt_cache_key) so a
            # multi-turn conversation keeps one up-to-date snapshot instead of N copies.
            if prompt_cache_key and not pinned:
                superseded = [
                    cid
                    for cid, e in self._entries.items()
                    if cid != cache_id
                    and e.model_key == model_key
                    and e.prompt_cache_key == prompt_cache_key
                    and not e.pinned
                ]
                for old_id in superseded:
                    old_entry = self._entries.pop(old_id, None)
                    if old_entry is not None:
                        (self.cache_dir / old_entry.file_name).unlink(missing_ok=True)

            existing = self._entries.get(cache_id)
            entry = PromptCacheEntry(
                cache_id=cache_id,
                model_key=model_key,
                model_name=model_name,
                chat_template=chat_template,
                max_context_len=max_context_len,
                file_name=file_name,
                prefix_text=reusable,
                prefix_sha256=hashlib.sha256(reusable.encode("utf-8")).hexdigest(),
                prefix_chars=len(reusable),
                full_prompt_chars=len(prompt),
                size_bytes=st.st_size,
                created_at=existing.created_at if existing is not None else now,
                last_used_at=now,
                hits=existing.hits if existing is not None else 0,
                label=(
                    label
                    if label is not None
                    else (existing.label if existing else None)
                ),
                prompt_cache_key=(
                    prompt_cache_key
                    if prompt_cache_key is not None
                    else (existing.prompt_cache_key if existing else None)
                ),
                pinned=pinned or (existing.pinned if existing is not None else False),
                prompt_tokens=(
                    prompt_tokens
                    if prompt_tokens > 0
                    else (existing.prompt_tokens if existing else 0)
                ),
            )
            self._entries[cache_id] = entry
            self._saves += 1
            self._enforce_quota_locked(protect_id=cache_id)
            self._persist_index_locked()
            return entry

    def _enforce_quota_locked(self, *, protect_id: str | None = None) -> None:
        total = sum(e.size_bytes for e in self._entries.values())
        if total <= self.max_cache_bytes:
            return
        # Evict oldest unpinned entries first; never evict protect_id or pinned entries.
        candidates = sorted(
            (
                e
                for e in self._entries.values()
                if not e.pinned and e.cache_id != protect_id
            ),
            key=lambda e: (e.last_used_at, e.created_at),
        )
        for victim in candidates:
            if total <= self.max_cache_bytes:
                break
            self._entries.pop(victim.cache_id, None)
            (self.cache_dir / victim.file_name).unlink(missing_ok=True)
            total -= victim.size_bytes
            self._evictions += 1

    def remove(self, cache_id_or_prefix: str) -> PromptCacheEntry | None:
        """Delete a single entry by exact cache_id, unambiguous prefix, or label."""
        with self._lock:
            self._ensure_loaded_locked()
            entry = self._resolve_entry_locked(cache_id_or_prefix)
            if entry is None:
                return None
            self._entries.pop(entry.cache_id, None)
            (self.cache_dir / entry.file_name).unlink(missing_ok=True)
            self._persist_index_locked()
            return entry

    def _resolve_entry_locked(self, ident: str) -> PromptCacheEntry | None:
        key = ident.strip()
        if not key:
            return None
        if key in self._entries:
            return self._entries[key]
        by_label = [e for e in self._entries.values() if e.label == key]
        if len(by_label) == 1:
            return by_label[0]
        by_prefix = [
            e for cid, e in self._entries.items() if cid.startswith(key.lower())
        ]
        if len(by_prefix) == 1:
            return by_prefix[0]
        return None

    def get(self, cache_id_or_prefix: str) -> PromptCacheEntry | None:
        with self._lock:
            self._ensure_loaded_locked()
            return self._resolve_entry_locked(cache_id_or_prefix)

    def clear(
        self,
        *,
        include_pinned: bool = False,
        model_name: str | None = None,
    ) -> int:
        with self._lock:
            self._ensure_loaded_locked()
            to_delete = [
                e
                for e in self._entries.values()
                if (include_pinned or not e.pinned)
                and (model_name is None or e.model_name == model_name)
            ]
            for e in to_delete:
                self._entries.pop(e.cache_id, None)
                (self.cache_dir / e.file_name).unlink(missing_ok=True)
            if to_delete:
                self._persist_index_locked()
            return len(to_delete)

    def list_entries(self, *, model_name: str | None = None) -> list[PromptCacheEntry]:
        with self._lock:
            self._ensure_loaded_locked()
            entries = [
                e
                for e in self._entries.values()
                if model_name is None or e.model_name == model_name
            ]
            entries.sort(key=lambda e: (not e.pinned, -e.last_used_at))
            return entries

    def stats_summary(self, *, include_paths: bool = False) -> dict[str, Any]:
        with self._lock:
            self._ensure_loaded_locked()
            total_bytes = sum(e.size_bytes for e in self._entries.values())
            pinned_count = sum(1 for e in self._entries.values() if e.pinned)
            summary = {
                "entries": len(self._entries),
                "pinned_entries": pinned_count,
                "size_bytes": total_bytes,
                "max_bytes": self.max_cache_bytes,
                "hits": self._hits,
                "misses": self._misses,
                "saves": self._saves,
                "evictions": self._evictions,
            }
            if include_paths:
                summary["dir"] = str(self.cache_dir)
            return summary
