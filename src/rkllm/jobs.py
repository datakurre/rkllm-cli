from collections import deque
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from typing import Any
import asyncio
import json
import logging
import os
import threading
import time
import uuid

logger = logging.getLogger("rkllm.jobs")

DEFAULT_JOBS_MAX_COUNT = 100
DEFAULT_JOBS_TTL_SECONDS = 24 * 60 * 60
DEFAULT_MAX_QUEUED_JOBS = 16
DEFAULT_MAX_QUEUED_MULTIMODAL_JOBS = 4
MAX_BUFFERED_EVENTS_PER_JOB = 4096

TERMINAL_JOB_STATUSES = frozenset({"completed", "failed", "cancelled"})
ACTIVE_JOB_STATUSES = frozenset(
    {"queued", "switching_model", "vision", "prefill", "generating"}
)


class JobQueueFullError(RuntimeError):
    """Raised when the async job queue has reached its configured limit."""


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
            "elapsed_ms": self.elapsed_ms(),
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
            "elapsed_ms": self.elapsed_ms(),
            "seq": self.seq,
            "content": self.content,
            "reasoning_content": self.reasoning_content,
            "tool_calls": list(self.tool_calls),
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

        if self.persist_to_disk:
            self._load_from_disk()

    def _job_file(self, job_id: str) -> Path:
        return self.jobs_dir / f"{job_id}.json"

    def _persist_job_locked(self, job: ChatJob) -> None:
        if not self.persist_to_disk:
            return
        try:
            self.jobs_dir.mkdir(parents=True, exist_ok=True)
            target = self._job_file(job.job_id)
            tmp = self.jobs_dir / f".{job.job_id}.{uuid.uuid4().hex[:8]}.tmp"
            payload = json.dumps(job.to_disk_dict(), ensure_ascii=False)
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, target)
        except OSError:
            logger.warning(
                "Failed to persist async job '%s' to %s",
                job.job_id,
                self.jobs_dir,
                exc_info=True,
            )

    def _unlink_job_locked(self, job_id: str) -> None:
        if not self.persist_to_disk:
            return
        try:
            self._job_file(job_id).unlink(missing_ok=True)
        except OSError:
            pass

    def _load_from_disk(self) -> None:
        if not self.jobs_dir.is_dir():
            return
        now = time.time()
        with self._lock:
            for path in sorted(self.jobs_dir.glob("job_*.json")):
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    logger.warning("Ignoring corrupt job file %s", path)
                    continue
                if not isinstance(raw, dict):
                    continue
                job = ChatJob.from_disk_dict(raw)
                if job is None:
                    continue
                if not job.is_terminal:
                    job.status = "failed"
                    job.finished_at = now
                    job.error = {
                        "message": "Server restarted before job completed.",
                        "type": "server_error",
                        "code": "server_restarted",
                    }
                    self._persist_job_locked(job)
                self._jobs[job.job_id] = job
                if job.client_request_id:
                    self._by_client_req_id[job.client_request_id] = job.job_id
            self._prune_locked(now)

    def _prune_locked(self, now: float | None = None) -> None:
        ref_now = time.time() if now is None else now
        expired_ids: list[str] = []
        for jid, job in self._jobs.items():
            if not job.is_terminal:
                continue
            ref_ts = job.finished_at if job.finished_at is not None else job.created_at
            if (ref_now - ref_ts) > self.ttl_seconds:
                expired_ids.append(jid)
        for jid in expired_ids:
            self._evict_locked(jid)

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
            job._subscribers.add(q)
        return q

    def unsubscribe(self, job: ChatJob, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            job._subscribers.discard(q)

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
            self._broadcast_locked(job, ev)

    def finish_completed(
        self,
        job: ChatJob,
        *,
        finish_reason: str,
        usage: dict[str, Any],
    ) -> None:
        with self._lock:
            if job.is_terminal:
                return
            job.status = "completed"
            job.finished_at = time.time()
            job.finish_reason = finish_reason
            job.usage = usage
            job.seq += 1
            job._events.clear()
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
                    "elapsed_ms": job.elapsed_ms(),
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

    def get_replay_plan(
        self, job: ChatJob, after_seq: int
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Determine whether a reconnecting stream needs a full snapshot or exact delta replay."""
        with self._lock:
            if job.is_terminal or after_seq <= 0:
                return True, []
            if after_seq == job.seq:
                return False, []
            if after_seq > job.seq or not job._events:
                return True, []
            oldest_seq = job._events[0][0]
            if after_seq + 1 < oldest_seq:
                return True, []
            replay = [ev for seq, ev in job._events if seq > after_seq]
            return False, replay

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
