from collections import deque
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from rkllm.chromium_sandbox import sanitize_sandbox_filename
from typing import Any
import asyncio
import base64
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid


logger = logging.getLogger("rkllm.jobs")

DEFAULT_JOBS_MAX_COUNT = 100
DEFAULT_JOBS_TTL_SECONDS = 24 * 60 * 60
DEFAULT_MAX_QUEUED_JOBS = 16
DEFAULT_MAX_QUEUED_MULTIMODAL_JOBS = 4
MAX_BUFFERED_EVENTS_PER_JOB = 4096
MAX_SUBSCRIBERS_PER_JOB = 16
MAX_ATTACHMENTS_PER_JOB = 16
MAX_JOB_ATTACHMENTS_TOTAL_BYTES = 25 * 1024 * 1024
_JOB_ID_RE = re.compile(r"^job_[a-f0-9]{12,64}$")

TERMINAL_JOB_STATUSES = frozenset({"completed", "failed", "cancelled"})
ACTIVE_JOB_STATUSES = frozenset(
    {"queued", "switching_model", "vision", "prefill", "generating"}
)


class JobQueueFullError(RuntimeError):
    """Raised when the async job queue has reached its configured limit."""


class JobSubscriberLimitError(ValueError):
    """Raised when a job already has the maximum number of SSE subscribers."""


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


def default_jobs_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "rkllm" / "jobs"


@dataclass
class ChatJob:
    job_id: str
    model: str
    status: str = "queued"
    client_request_id: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    first_token_at: float | None = None
    finished_at: float | None = None
    content: str = ""
    reasoning_content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None
    usage: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    seq: int = 0
    has_images: bool = False
    request_payload: dict[str, Any] | None = None
    turns: list[dict[str, Any]] = field(default_factory=list)
    last_round_elapsed_ms: int | None = None

    # Runtime-only fields (never written to disk)
    _events: deque[tuple[int, dict[str, Any]]] = field(
        default_factory=lambda: deque(maxlen=MAX_BUFFERED_EVENTS_PER_JOB),
        repr=False,
    )
    _subscribers: set[asyncio.Queue[dict[str, Any]]] = field(
        default_factory=set,
        repr=False,
    )
    _task: asyncio.Task[Any] | None = field(default=None, repr=False)
    _cancel_requested: bool = field(default=False, repr=False)

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_JOB_STATUSES

    def elapsed_ms(self, now: float | None = None) -> int:
        ref_now = time.time() if now is None else now
        end = self.finished_at if self.finished_at is not None else ref_now
        start = self.started_at if self.started_at is not None else self.created_at
        return max(0, int(round((end - start) * 1000.0)))

    def to_disk_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "client_request_id": self.client_request_id,
            "model": self.model,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "first_token_at": self.first_token_at,
            "finished_at": self.finished_at,
            "content": self.content,
            "reasoning_content": self.reasoning_content,
            "tool_calls": list(self.tool_calls),
            "finish_reason": self.finish_reason,
            "usage": self.usage,
            "error": self.error,
            "seq": self.seq,
            "has_images": self.has_images,
            "request_payload": self.request_payload,
            "turns": list(self.turns),
        }

    @classmethod
    def from_disk_dict(cls, raw: dict[str, Any]) -> "ChatJob | None":
        job_id = raw.get("job_id")
        model = raw.get("model")
        status = raw.get("status")
        if (
            not isinstance(job_id, str)
            or not job_id
            or not isinstance(model, str)
            or not isinstance(status, str)
        ):
            return None
        tool_calls = raw.get("tool_calls")
        turns = raw.get("turns")
        return cls(
            job_id=job_id,
            client_request_id=(
                str(raw["client_request_id"])
                if isinstance(raw.get("client_request_id"), str)
                else None
            ),
            model=model,
            status=status,
            created_at=float(raw.get("created_at") or time.time()),
            started_at=(
                float(raw["started_at"]) if raw.get("started_at") is not None else None
            ),
            first_token_at=(
                float(raw["first_token_at"])
                if raw.get("first_token_at") is not None
                else None
            ),
            finished_at=(
                float(raw["finished_at"])
                if raw.get("finished_at") is not None
                else None
            ),
            content=str(raw.get("content") or ""),
            reasoning_content=str(raw.get("reasoning_content") or ""),
            tool_calls=list(tool_calls) if isinstance(tool_calls, list) else [],
            finish_reason=(
                str(raw["finish_reason"])
                if isinstance(raw.get("finish_reason"), str)
                else None
            ),
            usage=raw.get("usage") if isinstance(raw.get("usage"), dict) else None,
            error=raw.get("error") if isinstance(raw.get("error"), dict) else None,
            seq=int(raw.get("seq") or 0),
            has_images=bool(raw.get("has_images", False)),
            request_payload=(
                raw.get("request_payload")
                if isinstance(raw.get("request_payload"), dict)
                else None
            ),
            turns=list(turns) if isinstance(turns, list) else [],
        )

    def to_summary_dict(
        self,
        *,
        queue_position: int | None = None,
        queue_depth: int | None = None,
    ) -> dict[str, Any]:
        """Metadata-only view for job listings (never exposes content or prompts)."""
        return {
            "id": self.job_id,
            "job_id": self.job_id,
            "object": "chat.completion.job",
            "model": self.model,
            "status": self.status,
            "queue_position": queue_position,
            "queue_depth": queue_depth,
            "created_at": round(self.created_at, 3),
            "started_at": (
                round(self.started_at, 3) if self.started_at is not None else None
            ),
            "finished_at": (
                round(self.finished_at, 3) if self.finished_at is not None else None
            ),
            "elapsed_ms": (
                self.last_round_elapsed_ms
                if self.last_round_elapsed_ms is not None
                else self.elapsed_ms()
            ),
            "seq": self.seq,
            "content_chars": len(self.content),
            "reasoning_chars": len(self.reasoning_content),
            "tool_calls_count": len(self.tool_calls),
            "finish_reason": self.finish_reason,
            "usage": self.usage,
            "has_error": self.error is not None,
        }

    def to_public_dict(
        self,
        *,
        queue_position: int | None = None,
        queue_depth: int | None = None,
    ) -> dict[str, Any]:
        return {
            "id": self.job_id,
            "job_id": self.job_id,
            "object": "chat.completion.job",
            "client_request_id": self.client_request_id,
            "model": self.model,
            "status": self.status,
            "queue_position": queue_position,
            "queue_depth": queue_depth,
            "created_at": round(self.created_at, 3),
            "started_at": (
                round(self.started_at, 3) if self.started_at is not None else None
            ),
            "first_token_at": (
                round(self.first_token_at, 3)
                if self.first_token_at is not None
                else None
            ),
            "finished_at": (
                round(self.finished_at, 3) if self.finished_at is not None else None
            ),
            "elapsed_ms": (
                self.last_round_elapsed_ms
                if self.last_round_elapsed_ms is not None
                else self.elapsed_ms()
            ),
            "seq": self.seq,
            "content": self.content,
            "reasoning_content": self.reasoning_content,
            "tool_calls": list(self.tool_calls),
            "turns": list(self.turns),
            "finish_reason": self.finish_reason,
            "usage": self.usage,
            "error": self.error,
        }


class ChatJobManager:
    """Bounded in-memory + disk-persisted store for detached async chat completion jobs."""

    def __init__(
        self,
        *,
        jobs_dir: str | Path | None = None,
        max_jobs: int = DEFAULT_JOBS_MAX_COUNT,
        ttl_seconds: float = DEFAULT_JOBS_TTL_SECONDS,
        max_queued_jobs: int = DEFAULT_MAX_QUEUED_JOBS,
        max_queued_multimodal_jobs: int = DEFAULT_MAX_QUEUED_MULTIMODAL_JOBS,
        persist_to_disk: bool = True,
    ):
        self.jobs_dir: Path = (
            Path(os.path.expanduser(str(jobs_dir))).resolve()
            if jobs_dir
            else default_jobs_dir()
        )
        self.max_jobs = max(1, int(max_jobs))
        self.ttl_seconds = max(60.0, float(ttl_seconds))
        self.max_queued_jobs = max(1, int(max_queued_jobs))
        self.max_queued_multimodal_jobs = max(1, int(max_queued_multimodal_jobs))
        self.persist_to_disk = bool(persist_to_disk)

        self._lock = threading.RLock()
        self._jobs: dict[str, ChatJob] = {}
        self._by_client_req_id: dict[str, str] = {}
        self._mem_attachments: dict[str, tuple[dict[str, str], dict[str, bytes]]] = {}
        self._db: sqlite3.Connection | None = None

        if self.persist_to_disk:
            self._init_db()
            self._load_from_disk()

    def _init_db(self) -> None:
        try:
            _ensure_private_dir(self.jobs_dir)
            db_path = self.jobs_dir / "jobs.db"
            conn = sqlite3.connect(str(db_path), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    client_request_id TEXT UNIQUE,
                    model TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    started_at REAL,
                    first_token_at REAL,
                    finished_at REAL,
                    content TEXT NOT NULL DEFAULT '',
                    reasoning_content TEXT NOT NULL DEFAULT '',
                    tool_calls_json TEXT NOT NULL DEFAULT '[]',
                    finish_reason TEXT,
                    usage_json TEXT,
                    error_json TEXT,
                    seq INTEGER NOT NULL DEFAULT 0,
                    has_images INTEGER NOT NULL DEFAULT 0,
                    request_json TEXT,
                    turns_json TEXT NOT NULL DEFAULT '[]'
                )
                """
            )
            cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(jobs)").fetchall()
            }
            if "turns_json" not in cols:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN turns_json TEXT NOT NULL DEFAULT '[]'"
                )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS job_events (
                    job_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (job_id, seq),
                    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
                )
                """
            )
            conn.commit()
            for suffix in ("", "-wal", "-shm"):
                _chmod_private_file(self.jobs_dir / f"jobs.db{suffix}")
            self._db = conn
        except OSError:
            logger.warning(
                "Failed to initialize SQLite jobs.db in %s",
                self.jobs_dir,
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

    def _persist_job_locked(self, job: ChatJob) -> None:
        if not self.persist_to_disk or self._db is None:
            return
        try:
            self._db.execute(
                """
                INSERT INTO jobs (
                    job_id, client_request_id, model, status, created_at,
                    started_at, first_token_at, finished_at, content,
                    reasoning_content, tool_calls_json, finish_reason,
                    usage_json, error_json, seq, has_images, request_json,
                    turns_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status=excluded.status,
                    started_at=excluded.started_at,
                    first_token_at=excluded.first_token_at,
                    finished_at=excluded.finished_at,
                    content=excluded.content,
                    reasoning_content=excluded.reasoning_content,
                    tool_calls_json=excluded.tool_calls_json,
                    finish_reason=excluded.finish_reason,
                    usage_json=excluded.usage_json,
                    error_json=excluded.error_json,
                    seq=excluded.seq,
                    request_json=excluded.request_json,
                    turns_json=excluded.turns_json
                """,
                (
                    job.job_id,
                    job.client_request_id,
                    job.model,
                    job.status,
                    job.created_at,
                    job.started_at,
                    job.first_token_at,
                    job.finished_at,
                    job.content,
                    job.reasoning_content,
                    json.dumps(job.tool_calls, ensure_ascii=False),
                    job.finish_reason,
                    (
                        json.dumps(job.usage, ensure_ascii=False)
                        if job.usage is not None
                        else None
                    ),
                    (
                        json.dumps(job.error, ensure_ascii=False)
                        if job.error is not None
                        else None
                    ),
                    job.seq,
                    1 if job.has_images else 0,
                    (
                        json.dumps(job.request_payload, ensure_ascii=False)
                        if job.request_payload is not None
                        else None
                    ),
                    json.dumps(job.turns, ensure_ascii=False),
                ),
            )
            self._db.commit()
        except sqlite3.Error:
            logger.warning(
                "Failed to persist async job '%s' to SQLite",
                job.job_id,
                exc_info=True,
            )

    def _persist_event_locked(
        self, job_id: str, seq: int, event_type: str, ev: dict[str, Any]
    ) -> None:
        if not self.persist_to_disk or self._db is None:
            return
        try:
            self._db.execute(
                """
                INSERT OR REPLACE INTO job_events (job_id, seq, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    seq,
                    event_type,
                    json.dumps(ev, ensure_ascii=False),
                    time.time(),
                ),
            )
            self._db.commit()
        except sqlite3.Error:
            logger.warning(
                "Failed to persist event seq=%d for job '%s'",
                seq,
                job_id,
                exc_info=True,
            )

    def _unlink_job_locked(self, job_id: str) -> None:
        self._delete_job_attachments_locked(job_id)
        if not self.persist_to_disk:
            return
        if self._db is not None:
            try:
                self._db.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
                self._db.commit()
            except sqlite3.Error:
                pass
        try:
            (self.jobs_dir / f"{job_id}.json").unlink(missing_ok=True)
        except OSError:
            pass

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> ChatJob:
        return ChatJob(
            job_id=str(row["job_id"]),
            client_request_id=row["client_request_id"],
            model=str(row["model"]),
            status=str(row["status"]),
            created_at=float(row["created_at"]),
            started_at=row["started_at"],
            first_token_at=row["first_token_at"],
            finished_at=row["finished_at"],
            content=str(row["content"] or ""),
            reasoning_content=str(row["reasoning_content"] or ""),
            tool_calls=json.loads(row["tool_calls_json"] or "[]"),
            finish_reason=row["finish_reason"],
            usage=json.loads(row["usage_json"]) if row["usage_json"] else None,
            error=json.loads(row["error_json"]) if row["error_json"] else None,
            seq=int(row["seq"] or 0),
            has_images=bool(row["has_images"]),
            request_payload=(
                json.loads(row["request_json"]) if row["request_json"] else None
            ),
            turns=(
                json.loads(row["turns_json"])
                if "turns_json" in row.keys() and row["turns_json"]
                else []
            ),
        )

    def _load_from_disk(self) -> None:
        if self._db is None:
            return
        now = time.time()
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM jobs ORDER BY created_at ASC"
            ).fetchall()
            for row in rows:
                job = self._row_to_job(row)
                if not job.is_terminal:
                    job.status = "failed"
                    job.finished_at = now
                    job.error = {
                        "message": "Server restarted before job completed.",
                        "type": "server_error",
                        "code": "server_restarted",
                    }
                    self._persist_job_locked(job)
                if job.is_terminal and job.request_payload is not None:
                    self._scrub_finished_locked(job)
                    self._persist_job_locked(job)
                self._jobs[job.job_id] = job
                if job.client_request_id:
                    self._by_client_req_id[job.client_request_id] = job.job_id

            # Migrate any legacy job_*.json files if present
            if self.jobs_dir.is_dir():
                for path in sorted(self.jobs_dir.glob("job_*.json")):
                    try:
                        raw = json.loads(path.read_text(encoding="utf-8"))
                    except Exception:
                        continue
                    if not isinstance(raw, dict):
                        continue
                    job = ChatJob.from_disk_dict(raw)
                    if job is not None and not _JOB_ID_RE.match(job.job_id):
                        logger.warning(
                            "Skipping legacy job file %s with invalid job_id", path.name
                        )
                        path.unlink(missing_ok=True)
                        continue
                    if job is None or job.job_id in self._jobs:
                        path.unlink(missing_ok=True)
                        continue
                    if not job.is_terminal:
                        job.status = "failed"
                        job.finished_at = now
                        job.error = {
                            "message": "Server restarted before job completed.",
                            "type": "server_error",
                            "code": "server_restarted",
                        }
                    self._jobs[job.job_id] = job
                    if job.client_request_id:
                        self._by_client_req_id[job.client_request_id] = job.job_id
                    self._persist_job_locked(job)
                    path.unlink(missing_ok=True)

            self._prune_locked(now)
            self._sweep_orphan_attachments_locked()

    def _sweep_orphan_attachments_locked(self) -> int:
        """Delete leftover per-job attachment directories for missing or terminal jobs."""
        if not self.persist_to_disk:
            return 0
        att_root = self.jobs_dir / "attachments"
        if not att_root.is_dir():
            return 0
        removed = 0
        try:
            entries = list(att_root.iterdir())
        except OSError:
            return 0
        for entry in entries:
            job = self._jobs.get(entry.name)
            if job is None or job.is_terminal:
                try:
                    if entry.is_symlink() or entry.is_file():
                        entry.unlink(missing_ok=True)
                    else:
                        shutil.rmtree(entry, ignore_errors=True)
                    removed += 1
                except OSError:
                    pass
        if removed:
            logger.info("Swept %d orphan job attachment entry/entries on startup.", removed)
        return removed

    def _prune_locked(self, now: float | None = None) -> int:
        ref_now = time.time() if now is None else now
        expired_ids: list[str] = []
        for jid, job in self._jobs.items():
            if job.is_terminal:
                ref_ts = (
                    job.finished_at if job.finished_at is not None else job.created_at
                )
                if (ref_now - ref_ts) > self.ttl_seconds:
                    expired_ids.append(jid)
            elif job.status == "awaiting_client_tool":
                ref_ts = (
                    job.started_at if job.started_at is not None else job.created_at
                )
                if (ref_now - ref_ts) > self.ttl_seconds:
                    expired_ids.append(jid)
        for jid in expired_ids:
            self._evict_locked(jid)

        evicted = len(expired_ids)
        if len(self._jobs) > self.max_jobs:
            terminal_jobs = [j for j in self._jobs.values() if j.is_terminal]
            terminal_jobs.sort(
                key=lambda j: (
                    j.finished_at if j.finished_at is not None else j.created_at
                )
            )
            excess = len(self._jobs) - self.max_jobs
            for job in terminal_jobs[:excess]:
                self._evict_locked(job.job_id)
                evicted += 1
        return evicted

    def cleanup(self, *, now: float | None = None) -> int:
        """Prune expired terminal and stale awaiting-tool jobs from memory and SQLite."""
        with self._lock:
            return self._prune_locked(now=now)

    def _evict_locked(self, job_id: str) -> None:
        job = self._jobs.pop(job_id, None)
        if job is not None and job.client_request_id:
            if self._by_client_req_id.get(job.client_request_id) == job_id:
                self._by_client_req_id.pop(job.client_request_id, None)
        self._unlink_job_locked(job_id)

    def create_job(
        self,
        *,
        model: str,
        client_request_id: str | None = None,
        has_images: bool = False,
        request_payload: dict[str, Any] | None = None,
    ) -> tuple[ChatJob, bool]:
        """Create a new queued job or return an existing one for the same client_request_id."""
        norm_req_id = (
            client_request_id.strip()[:128]
            if isinstance(client_request_id, str) and client_request_id.strip()
            else None
        )
        with self._lock:
            self._prune_locked()
            if norm_req_id is not None:
                existing_id = self._by_client_req_id.get(norm_req_id)
                if existing_id is not None:
                    existing = self._jobs.get(existing_id)
                    if existing is not None:
                        return existing, False

            active_count = sum(1 for j in self._jobs.values() if not j.is_terminal)
            if active_count >= self.max_queued_jobs:
                raise JobQueueFullError(
                    f"Async job queue is full ({active_count}/{self.max_queued_jobs} active jobs). "
                    "Please wait for queued jobs to finish."
                )
            if has_images:
                active_mm = sum(
                    1 for j in self._jobs.values() if not j.is_terminal and j.has_images
                )
                if active_mm >= self.max_queued_multimodal_jobs:
                    raise JobQueueFullError(
                        f"Too many queued multimodal jobs ({active_mm}/{self.max_queued_multimodal_jobs}). "
                        "Please wait for existing image jobs to finish."
                    )

            job = ChatJob(
                job_id=f"job_{uuid.uuid4().hex}",
                model=model,
                status="queued",
                client_request_id=norm_req_id,
                created_at=time.time(),
                has_images=has_images,
                request_payload=request_payload,
            )
            self._jobs[job.job_id] = job
            if norm_req_id is not None:
                self._by_client_req_id[norm_req_id] = job.job_id
            self._persist_job_locked(job)
            self._prune_locked()
            return job, True

    def get(self, job_id: str) -> ChatJob | None:
        with self._lock:
            self._prune_locked()
            return self._jobs.get(job_id)

    def list_jobs(self, *, limit: int = 50) -> list[ChatJob]:
        with self._lock:
            self._prune_locked()
            jobs = sorted(
                self._jobs.values(),
                key=lambda j: j.created_at,
                reverse=True,
            )
            return jobs[: max(1, min(200, int(limit)))]

    def delete(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return False
            if not job.is_terminal:
                raise ValueError(
                    "Cannot delete an active or queued job; cancel it first."
                )
            self._evict_locked(job_id)
            return True

    def subscribe(self, job: ChatJob) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1024)
        with self._lock:
            if len(job._subscribers) >= MAX_SUBSCRIBERS_PER_JOB:
                raise JobSubscriberLimitError(
                    f"Too many concurrent event streams for job '{job.job_id}' "
                    f"(max {MAX_SUBSCRIBERS_PER_JOB})."
                )
            job._subscribers.add(q)
        return q

    def unsubscribe(self, job: ChatJob, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            job._subscribers.discard(q)

    def subscriber_count(self, job: ChatJob) -> int:
        with self._lock:
            return len(job._subscribers)

    def _attachments_dir_for(self, job_id: str) -> Path:
        if not _JOB_ID_RE.match(job_id):
            raise ValueError(f"Invalid job_id for attachment path: '{job_id}'")
        return self.jobs_dir / "attachments" / job_id

    def _delete_job_attachments_locked(self, job_id: str) -> None:
        self._mem_attachments.pop(job_id, None)
        if self.persist_to_disk and _JOB_ID_RE.match(job_id):
            att_dir = self.jobs_dir / "attachments" / job_id
            if att_dir.exists():
                shutil.rmtree(att_dir, ignore_errors=True)

    def delete_job_attachments(self, job_id: str) -> None:
        with self._lock:
            self._delete_job_attachments_locked(job_id)

    def save_job_attachments(
        self, job_id: str, attachments: list[dict[str, Any]]
    ) -> list[str]:
        """Validate and persist per-job text/binary attachments safely."""
        if not isinstance(attachments, list):
            raise ValueError("attachments must be a list of file objects.")
        if len(attachments) > MAX_ATTACHMENTS_PER_JOB:
            raise ValueError(
                f"Too many attachments ({len(attachments)}); maximum is {MAX_ATTACHMENTS_PER_JOB} per job."
            )

        text_files: dict[str, str] = {}
        binary_files: dict[str, bytes] = {}
        total_bytes = 0
        stored_names: list[str] = []

        for item in attachments:
            if not isinstance(item, dict):
                continue
            name = sanitize_sandbox_filename(item.get("name"))
            if not name:
                continue
            raw_b64 = item.get("data_base64")
            raw_text = item.get("content")
            if isinstance(raw_b64, str) and raw_b64.strip():
                b64_payload = raw_b64.strip()
                if b64_payload.startswith("data:") and ";base64," in b64_payload[:128]:
                    b64_payload = b64_payload.split(";base64,", 1)[1]
                try:
                    raw_bytes = base64.b64decode(b64_payload, validate=True)
                except Exception as exc:
                    raise ValueError(
                        f"Invalid base64 attachment data for '{name}': {exc}"
                    ) from exc
                total_bytes += len(raw_bytes)
                if total_bytes > MAX_JOB_ATTACHMENTS_TOTAL_BYTES:
                    raise ValueError(
                        f"Total attachment size exceeds limit ({MAX_JOB_ATTACHMENTS_TOTAL_BYTES // (1024 * 1024)} MiB)."
                    )
                binary_files[name] = raw_bytes
                stored_names.append(name)
            elif isinstance(raw_text, str):
                encoded = raw_text.encode("utf-8", errors="replace")
                total_bytes += len(encoded)
                if total_bytes > MAX_JOB_ATTACHMENTS_TOTAL_BYTES:
                    raise ValueError(
                        f"Total attachment size exceeds limit ({MAX_JOB_ATTACHMENTS_TOTAL_BYTES // (1024 * 1024)} MiB)."
                    )
                text_files[name] = raw_text
                stored_names.append(name)

        with self._lock:
            self._delete_job_attachments_locked(job_id)
            if not text_files and not binary_files:
                return []
            if self.persist_to_disk:
                base_dir = self.jobs_dir / "attachments"
                _ensure_private_dir(base_dir)
                att_dir = self._attachments_dir_for(job_id)
                _ensure_private_dir(att_dir)
                manifest_text: list[dict[str, str]] = []
                manifest_binary: list[dict[str, str]] = []
                idx = 0
                for fname, content in text_files.items():
                    rel = f"t_{idx:02d}.txt"
                    idx += 1
                    fpath = att_dir / rel
                    fpath.write_text(content, encoding="utf-8")
                    _chmod_private_file(fpath)
                    manifest_text.append({"name": fname, "file": rel})
                for fname, raw_bytes in binary_files.items():
                    rel = f"b_{idx:02d}.bin"
                    idx += 1
                    fpath = att_dir / rel
                    fpath.write_bytes(raw_bytes)
                    _chmod_private_file(fpath)
                    manifest_binary.append({"name": fname, "file": rel})
                manifest_path = att_dir / "manifest.json"
                manifest_path.write_text(
                    json.dumps(
                        {"text": manifest_text, "binary": manifest_binary},
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                _chmod_private_file(manifest_path)
            else:
                self._mem_attachments[job_id] = (dict(text_files), dict(binary_files))
        return stored_names

    def load_job_attachments(
        self, job_id: str
    ) -> tuple[dict[str, str], dict[str, bytes]]:
        """Load stored text and binary attachments for a job."""
        with self._lock:
            mem = self._mem_attachments.get(job_id)
            if mem is not None:
                return dict(mem[0]), dict(mem[1])
            if not self.persist_to_disk or not _JOB_ID_RE.match(job_id):
                return {}, {}
            att_dir = self.jobs_dir / "attachments" / job_id
            manifest_path = att_dir / "manifest.json"
            if not manifest_path.is_file():
                return {}, {}
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                return {}, {}
            text_files: dict[str, str] = {}
            binary_files: dict[str, bytes] = {}
            for entry in manifest.get("text") or []:
                if not isinstance(entry, dict):
                    continue
                fname = sanitize_sandbox_filename(entry.get("name"))
                rel = str(entry.get("file") or "")
                if not fname or not re.fullmatch(r"t_\d{2,4}\.txt", rel):
                    continue
                fpath = att_dir / rel
                if fpath.is_file():
                    text_files[fname] = fpath.read_text(encoding="utf-8", errors="replace")
            for entry in manifest.get("binary") or []:
                if not isinstance(entry, dict):
                    continue
                fname = sanitize_sandbox_filename(entry.get("name"))
                rel = str(entry.get("file") or "")
                if not fname or not re.fullmatch(r"b_\d{2,4}\.bin", rel):
                    continue
                fpath = att_dir / rel
                if fpath.is_file():
                    binary_files[fname] = fpath.read_bytes()
            return text_files, binary_files

    def _broadcast_locked(self, job: ChatJob, event: dict[str, Any]) -> None:
        dead: list[asyncio.Queue[dict[str, Any]]] = []
        for q in list(job._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            job._subscribers.discard(q)

    def publish_status(
        self,
        job: ChatJob,
        status: str,
        *,
        queue_position: int | None = None,
        queue_depth: int | None = None,
        persist: bool = False,
    ) -> None:
        with self._lock:
            if job.is_terminal:
                return
            job.status = status
            now = time.time()
            if status != "queued" and job.started_at is None:
                job.started_at = now
            if persist:
                self._persist_job_locked(job)
            self._broadcast_locked(
                job,
                {
                    "type": "status",
                    "job_id": job.job_id,
                    "status": job.status,
                    "queue_position": queue_position,
                    "queue_depth": queue_depth,
                    "seq": job.seq,
                    "elapsed_ms": job.elapsed_ms(now),
                },
            )

    def append_delta(
        self,
        job: ChatJob,
        *,
        content: str = "",
        reasoning_content: str = "",
        tool_calls: list[dict[str, Any]] | None = None,
    ) -> None:
        delta: dict[str, Any] = {}
        if reasoning_content:
            delta["reasoning_content"] = reasoning_content
        if content:
            delta["content"] = content
        if tool_calls:
            delta["tool_calls"] = tool_calls
        if not delta:
            return
        with self._lock:
            if job.is_terminal:
                return
            now = time.time()
            if job.first_token_at is None:
                job.first_token_at = now
            if job.status != "generating":
                job.status = "generating"
            if reasoning_content:
                job.reasoning_content += reasoning_content
            if content:
                job.content += content
            if tool_calls:
                job.tool_calls.extend(tool_calls)
            job.seq += 1
            ev = {
                "type": "delta",
                "job_id": job.job_id,
                "seq": job.seq,
                "status": job.status,
                "delta": delta,
            }
            job._events.append((job.seq, ev))
            self._persist_event_locked(job.job_id, job.seq, "delta", ev)
            self._broadcast_locked(job, ev)

    def commit_server_tool_turn(
        self,
        job: ChatJob,
        *,
        tool_results: list[dict[str, Any]],
        usage: dict[str, Any] | None = None,
        elapsed_ms: int | None = None,
    ) -> dict[str, Any]:
        """Archive a completed server-side tool round and reset buffers for the next round."""
        with self._lock:
            if job.is_terminal:
                return {}
            turn_record: dict[str, Any] = {
                "content": job.content,
                "reasoning_content": job.reasoning_content,
                "tool_calls": list(job.tool_calls),
                "usage": usage,
                "elapsed_ms": (
                    elapsed_ms if elapsed_ms is not None else job.elapsed_ms()
                ),
                "tool_results": list(tool_results),
            }
            job.turns.append(turn_record)
            job.content = ""
            job.reasoning_content = ""
            job.tool_calls = []
            job.finish_reason = None
            job.seq += 1
            ev = {
                "type": "tool_turn",
                "job_id": job.job_id,
                "seq": job.seq,
                "status": "generating",
                "turn": turn_record,
                "turn_index": len(job.turns) - 1,
            }
            job._events.append((job.seq, ev))
            self._persist_job_locked(job)
            self._persist_event_locked(job.job_id, job.seq, "tool_turn", ev)
            self._broadcast_locked(job, ev)
            return turn_record

    def suspend_for_tool(
        self,
        job: ChatJob,
        *,
        finish_reason: str = "tool_calls",
        usage: dict[str, Any] | None = None,
    ) -> None:
        """Pause a job in awaiting_client_tool state and release the NPU worker."""
        with self._lock:
            if job.is_terminal:
                return
            job.status = "awaiting_client_tool"
            job.finish_reason = finish_reason
            if usage is not None:
                job.usage = usage
            job.seq += 1
            ev = {
                "type": "tool_call",
                "job_id": job.job_id,
                "seq": job.seq,
                "status": "awaiting_client_tool",
                "tool_calls": list(job.tool_calls),
                "finish_reason": finish_reason,
                "usage": job.usage,
                "elapsed_ms": job.elapsed_ms(),
            }
            job._events.append((job.seq, ev))
            self._persist_job_locked(job)
            self._persist_event_locked(job.job_id, job.seq, "tool_call", ev)
            self._broadcast_locked(job, ev)

    def resume_from_tool(self, job: ChatJob) -> None:
        """Re-enqueue a suspended job after client-side tool output is submitted."""
        with self._lock:
            if job.status != "awaiting_client_tool":
                raise ValueError(
                    f"Job '{job.job_id}' is '{job.status}', not 'awaiting_client_tool'."
                )
            job.status = "queued"
            job.tool_calls = []
            job.finish_reason = None
            job.seq += 1
            ev = {
                "type": "status",
                "job_id": job.job_id,
                "seq": job.seq,
                "status": "queued",
                "elapsed_ms": job.elapsed_ms(),
            }
            job._events.append((job.seq, ev))
            self._persist_job_locked(job)
            self._persist_event_locked(job.job_id, job.seq, "status", ev)
            self._broadcast_locked(job, ev)

    def finish_completed(
        self,
        job: ChatJob,
        *,
        finish_reason: str,
        usage: dict[str, Any],
        elapsed_ms: int | None = None,
    ) -> None:
        with self._lock:
            if job.is_terminal:
                return
            job.status = "completed"
            job.finished_at = time.time()
            job.finish_reason = finish_reason
            job.usage = usage
            if elapsed_ms is not None:
                job.last_round_elapsed_ms = max(0, int(elapsed_ms))
            eff_elapsed = (
                job.last_round_elapsed_ms
                if job.last_round_elapsed_ms is not None
                else job.elapsed_ms()
            )
            job.seq += 1
            job._events.clear()
            self._scrub_finished_locked(job)
            self._persist_job_locked(job)
            self._prune_locked()
            self._broadcast_locked(
                job,
                {
                    "type": "done",
                    "job_id": job.job_id,
                    "seq": job.seq,
                    "status": "completed",
                    "finish_reason": finish_reason,
                    "usage": usage,
                    "elapsed_ms": eff_elapsed,
                },
            )

    def finish_failed(
        self,
        job: ChatJob,
        *,
        message: str,
        error_type: str = "server_error",
        code: str | int = 500,
    ) -> None:
        with self._lock:
            if job.is_terminal:
                return
            job.status = "failed"
            job.finished_at = time.time()
            job.error = {
                "message": message,
                "type": error_type,
                "code": code,
            }
            job.seq += 1
            job._events.clear()
            self._scrub_finished_locked(job)
            self._persist_job_locked(job)
            self._prune_locked()
            self._broadcast_locked(
                job,
                {
                    "type": "error",
                    "job_id": job.job_id,
                    "seq": job.seq,
                    "status": "failed",
                    "error": job.error,
                    "elapsed_ms": job.elapsed_ms(),
                },
            )

    def finish_cancelled(
        self,
        job: ChatJob,
        *,
        usage: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            if job.is_terminal:
                return
            job.status = "cancelled"
            job.finished_at = time.time()
            if usage is not None:
                job.usage = usage
            job.seq += 1
            job._events.clear()
            self._scrub_finished_locked(job)
            self._persist_job_locked(job)
            self._prune_locked()
            self._broadcast_locked(
                job,
                {
                    "type": "cancelled",
                    "job_id": job.job_id,
                    "seq": job.seq,
                    "status": "cancelled",
                    "usage": job.usage,
                    "elapsed_ms": job.elapsed_ms(),
                },
            )

    def _scrub_finished_locked(self, job: ChatJob) -> None:
        """Drop prompt payloads, attachments, and replay events once a job reaches a terminal state."""
        self._delete_job_attachments_locked(job.job_id)
        job.request_payload = None
        if self.persist_to_disk and self._db is not None:
            try:
                self._db.execute(
                    "DELETE FROM job_events WHERE job_id = ?", (job.job_id,)
                )
                self._db.commit()
            except sqlite3.Error:
                logger.warning(
                    "Failed to delete persisted events for job '%s'",
                    job.job_id,
                    exc_info=True,
                )

    def get_replay_plan(
        self, job: ChatJob, after_seq: int
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Determine whether a reconnecting stream needs a full snapshot or exact delta replay."""
        with self._lock:
            if job.is_terminal or after_seq <= 0:
                return True, []
            if after_seq == job.seq:
                return False, []
            if after_seq > job.seq:
                return True, []
            if job._events:
                oldest_seq = job._events[0][0]
                if after_seq + 1 >= oldest_seq:
                    replay = [ev for seq, ev in job._events if seq > after_seq]
                    return False, replay
            if self._db is not None:
                rows = self._db.execute(
                    "SELECT payload_json FROM job_events WHERE job_id = ? AND seq > ? ORDER BY seq ASC",
                    (job.job_id, after_seq),
                ).fetchall()
                if rows:
                    return False, [json.loads(r["payload_json"]) for r in rows]
            return True, []

    def active_counts(self) -> tuple[int, int]:
        """Return (active_total, queued_only) among managed async jobs."""
        with self._lock:
            active = 0
            queued = 0
            for j in self._jobs.values():
                if not j.is_terminal:
                    active += 1
                    if j.status == "queued":
                        queued += 1
            return active, queued

    def cancel_all_pending_tasks(self) -> list[asyncio.Task[Any]]:
        tasks: list[asyncio.Task[Any]] = []
        with self._lock:
            for job in self._jobs.values():
                if not job.is_terminal:
                    job._cancel_requested = True
                    if job._task is not None and not job._task.done():
                        job._task.cancel()
                        tasks.append(job._task)
        return tasks
