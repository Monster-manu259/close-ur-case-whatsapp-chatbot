"""
In-memory job registry for asynchronous documentation runs.

A full run makes dozens of LLM calls and takes minutes, so the generate
endpoints return a job_id immediately and the work continues in the
background. This store is what GET /status/{job_id} reads.

In-process and non-durable by design — jobs are lost on restart, and a
multi-worker deployment would need a shared backend (Redis/DB) instead. That
is the same tradeoff the graph's MemorySaver checkpointer makes.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

# Job lifecycle.
STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"

_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_job(job_id: str, source_type: str, source: str) -> dict:
    """Register a new job in the queued state."""
    record = {
        "job_id": job_id,
        "status": STATUS_QUEUED,
        "stage": "queued",
        "source_type": source_type,
        "source": source,
        "created_at": _now(),
        "updated_at": _now(),
        "error": None,
        "result": None,
        # Filled in as the graph reports node completions; stays None for a run
        # that fails before its first node finishes.
        "progress": None,
    }
    with _lock:
        _jobs[job_id] = record
    return dict(record)


def update_job(job_id: str, **fields) -> None:
    """Patch a job record; unknown job ids are ignored."""
    with _lock:
        record = _jobs.get(job_id)
        if record is None:
            return
        record.update(fields)
        record["updated_at"] = _now()


def get_job(job_id: str) -> dict | None:
    """Return a copy of one job record, or None if it does not exist."""
    with _lock:
        record = _jobs.get(job_id)
        return dict(record) if record else None


def list_jobs() -> list[dict]:
    with _lock:
        return [dict(record) for record in _jobs.values()]
