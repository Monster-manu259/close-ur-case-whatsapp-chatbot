"""
Documentation generation endpoints (CLAUDE.md §8, item 11).

    POST /generate/git      -> start a run from a Git repo URL
    POST /generate/zip      -> start a run from an uploaded zip
    GET  /status/{job_id}   -> poll a run, and collect the finished document

A full run makes dozens of LLM calls, so these return a job_id immediately and
the pipeline executes in a background task. The existing /ingest endpoints
still run the analysis stages synchronously for quick inspection; these are
the full 14-section flow.
"""

from __future__ import annotations

import os
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, File, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, HttpUrl, field_validator, model_validator

from src.config.settings import settings
from src.core.exceptions import (
    BadRequestAPIException,
    InvalidZipFileException,
    NotFoundAPIException,
)
from src.core.job_store import (
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_RUNNING,
    create_job,
    get_job,
    update_job,
)
from src.graph.pipeline import STAGE_ORDER, run_pipeline
from src.models.graph_state import GraphState
from src.models.sections import (
    STATUS_NEEDS_HUMAN_REVIEW,
    STATUS_VERIFIED,
    applicable_sections,
)
from src.utils.document_assembler import write_document, write_pdf
from src.utils.ingestion_helper import extract_zip, new_job_id, sanitize_git_url

generate_router = APIRouter(prefix="/generate", tags=["generation"])
status_router = APIRouter(tags=["generation"])


# --------------------------------------------------------------------------- #
# Schemas                                                                     #
# --------------------------------------------------------------------------- #
class GenerateGitRequest(BaseModel):
    repo_url: HttpUrl
    visibility: Literal["public", "private"] = "public"
    access_token: Optional[str] = None

    @field_validator("access_token")
    @classmethod
    def _strip_token(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return v.strip() or None

    @model_validator(mode="after")
    def _require_token_for_private(self) -> "GenerateGitRequest":
        if self.visibility == "private" and not self.access_token:
            raise ValueError("Access Token is required for private repositories.")
        return self


class JobAcceptedResponse(BaseModel):
    """Returned as soon as a run is queued."""
    message: str
    job_id: str
    status: str
    status_url: str


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    stage: str
    created_at: str
    updated_at: str
    error: Optional[str] = None
    result: Optional[dict] = None
    # Live view of a run in flight: which stages are done, which sections have
    # been drafted/verified so far. None until the first node completes.
    progress: Optional[dict] = None


# --------------------------------------------------------------------------- #
# Background worker                                                           #
# --------------------------------------------------------------------------- #
def _summarize_run(state: GraphState) -> dict:
    """Compact, API-friendly view of a finished run."""
    section_view = {}
    for section_id in applicable_sections(state.section_plan):
        record = state.sections.get(section_id) or {}
        section_view[section_id] = {
            "status": record.get("status"),
            "retry_count": record.get("retry_count", 0),
            "verification_notes": record.get("verification_notes", ""),
        }

    statuses = [entry["status"] for entry in section_view.values()]
    return {
        "final_document": state.final_document,
        "document_path": state.ingestion_meta.get("document_path"),
        "pdf_path": state.ingestion_meta.get("pdf_path"),
        "sections": section_view,
        "section_plan": state.section_plan,
        "counts": {
            "total": len(section_view),
            "verified": statuses.count(STATUS_VERIFIED),
            "needs_human_review": statuses.count(STATUS_NEEDS_HUMAN_REVIEW),
        },
        "errors": state.errors,
    }


def _ingestion_failure_message(errors: list) -> str:
    """Pull the original IngestionAgent error out of state.errors, if any."""
    for err in errors:
        if err.get("agent") == "IngestionAgent":
            return err.get("error") or "Ingestion failed."
    return "Ingestion failed: no project files were available to analyze."


def _make_progress_reporter(job_id: str):
    """
    Build the callback `run_pipeline` invokes as each graph node completes.

    Keeps the reported stage monotonic: the drafting/verification retry loop
    revisits earlier nodes, and a progress display that jumped backwards would
    read as the run losing ground rather than correcting one section.
    """
    highest = -1

    def report(stage: str, snapshot: dict) -> None:
        nonlocal highest
        index = STAGE_ORDER.index(stage) if stage in STAGE_ORDER else -1
        highest = max(highest, index)
        current = STAGE_ORDER[highest] if highest >= 0 else STAGE_ORDER[0]

        section_plan = snapshot.get("section_plan") or {}
        planned = applicable_sections(section_plan)
        sections = snapshot.get("sections") or {}

        # Only the sections the Planner marked applicable are ever drafted, so
        # anything else in `sections` would inflate the denominator.
        live = {
            section_id: {
                "status": (sections.get(section_id) or {}).get("status"),
                "retry_count": (sections.get(section_id) or {}).get("retry_count", 0),
            }
            for section_id in planned
        }
        settled = [
            entry["status"]
            for entry in live.values()
            if entry["status"] in (STATUS_VERIFIED, STATUS_NEEDS_HUMAN_REVIEW)
        ]

        update_job(
            job_id,
            stage=current,
            progress={
                "stage": current,
                "stage_order": STAGE_ORDER,
                "completed_stages": STAGE_ORDER[:highest],
                "sections": live,
                "sections_total": len(planned),
                "sections_settled": len(settled),
            },
        )

    return report


def _run_job(job_id: str, state: GraphState) -> None:
    """Execute the pipeline and record the outcome against the job."""
    update_job(job_id, status=STATUS_RUNNING, stage="ingestion")
    try:
        result = run_pipeline(state, on_progress=_make_progress_reporter(job_id))

        # IngestionAgent captures its own failures into state.errors instead of
        # raising (CLAUDE.md §9); the graph then short-circuits straight to
        # assembly (see route_after_ingestion in pipeline.py) rather than
        # running the rest of the pipeline against nothing. Report that as a
        # failed job with the real reason, not "completed" with an empty doc.
        if not result.project_snapshot:
            update_job(
                job_id,
                status=STATUS_FAILED,
                stage="failed",
                error=_ingestion_failure_message(result.errors),
            )
            return

        results_dir = os.path.join(settings.RESULTS_BASE_PATH, job_id)
        result.ingestion_meta["document_path"] = write_document(result, results_dir)

        # A PDF that fails to render must not fail the run — the Markdown is
        # the primary deliverable, so record the reason and carry on.
        try:
            result.ingestion_meta["pdf_path"] = write_pdf(
                result.final_document, os.path.join(results_dir, "DOCUMENTATION.pdf")
            )
        except Exception as pdf_exc:  # noqa: BLE001
            result.errors.append(
                {"agent": "write_pdf", "error": str(pdf_exc), "type": type(pdf_exc).__name__}
            )

        update_job(
            job_id,
            status=STATUS_COMPLETED,
            stage="done",
            result=_summarize_run(result),
        )
    except Exception as exc:  # noqa: BLE001 - a failed job must not kill the worker
        update_job(job_id, status=STATUS_FAILED, stage="failed", error=str(exc))


# --------------------------------------------------------------------------- #
# Endpoints                                                                   #
# --------------------------------------------------------------------------- #
@generate_router.post(
    "/git",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAcceptedResponse,
)
async def generate_from_git(
    payload: GenerateGitRequest, background_tasks: BackgroundTasks
) -> JobAcceptedResponse:
    """Queue a documentation run for a Git repository."""
    token = payload.access_token if payload.visibility == "private" else None
    job_id = new_job_id()
    clean_url = sanitize_git_url(str(payload.repo_url))

    repo_name = clean_url.rstrip("/").split("/")[-1].removesuffix(".git")

    create_job(job_id, source_type="git", source=clean_url)
    state = GraphState(
        source_type="git",
        source_path=clean_url,
        job_id=job_id,
        ingestion_meta={
            "job_id": job_id,
            "access_token": token,
            "project_name": repo_name,
        },
    )
    background_tasks.add_task(_run_job, job_id, state)

    return JobAcceptedResponse(
        message="Documentation generation started.",
        job_id=job_id,
        status="queued",
        status_url=f"/status/{job_id}",
    )


@generate_router.post(
    "/zip",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAcceptedResponse,
)
async def generate_from_zip(
    background_tasks: BackgroundTasks, file: UploadFile = File(...)
) -> JobAcceptedResponse:
    """Queue a documentation run for an uploaded zip archive."""
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise InvalidZipFileException("Uploaded file must be a .zip archive.")

    contents = await file.read()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(contents) > max_bytes:
        raise InvalidZipFileException(
            f"Zip file exceeds the {settings.MAX_UPLOAD_SIZE_MB}MB limit."
        )

    # Extract here (we hold the bytes), then let the graph scan + analyze.
    job_id = new_job_id()
    extract_path = extract_zip(contents, file.filename, job_id)
    project_name = os.path.splitext(os.path.basename(file.filename))[0]

    create_job(job_id, source_type="zip", source=file.filename)
    state = GraphState(
        source_type="zip",
        source_path=extract_path,
        job_id=job_id,
        ingestion_meta={"job_id": job_id, "project_name": project_name},
    )
    background_tasks.add_task(_run_job, job_id, state)

    return JobAcceptedResponse(
        message="Documentation generation started.",
        job_id=job_id,
        status="queued",
        status_url=f"/status/{job_id}",
    )


@status_router.get(
    "/status/{job_id}",
    status_code=status.HTTP_200_OK,
    response_model=JobStatusResponse,
)
async def get_generation_status(job_id: str) -> JobStatusResponse:
    """Poll a run. The finished document is included once status is completed."""
    record = get_job(job_id)
    if record is None:
        raise NotFoundAPIException(f"No job found with id '{job_id}'.")
    return JobStatusResponse(**{
        key: record.get(key)
        for key in (
            "job_id", "status", "stage", "created_at", "updated_at", "error",
            "result", "progress",
        )
    })


@status_router.get("/download/{job_id}", status_code=status.HTTP_200_OK)
async def download_document(job_id: str, format: Literal["pdf", "md"] = "pdf"):
    """
    Download the finished document as a file.

    /status returns the Markdown inline and reports server-side paths; this is
    what actually hands the artifact back to the caller.
    """
    record = get_job(job_id)
    if record is None:
        raise NotFoundAPIException(f"No job found with id '{job_id}'.")

    if record["status"] != STATUS_COMPLETED:
        raise BadRequestAPIException(
            f"Job '{job_id}' is '{record['status']}', not completed. "
            "Poll /status/{job_id} until it reports 'completed'."
        )

    result = record.get("result") or {}
    path = result.get("pdf_path" if format == "pdf" else "document_path")
    if not path or not os.path.exists(path):
        raise NotFoundAPIException(
            f"No {format.upper()} available for job '{job_id}'. "
            "PDF rendering may have failed — check the run's 'errors'."
        )

    return FileResponse(
        path=path,
        media_type="application/pdf" if format == "pdf" else "text/markdown",
        filename=f"DOCUMENTATION-{job_id[:8]}.{format}",
    )
