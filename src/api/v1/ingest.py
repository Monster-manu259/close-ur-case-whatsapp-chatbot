import os
from typing import Literal, Optional

from fastapi import APIRouter, File, UploadFile, status
from pydantic import BaseModel, HttpUrl, field_validator, model_validator

from src.config.settings import settings
from src.core.exceptions import InvalidZipFileException
from src.graph.pipeline import run_pipeline
from src.models.graph_state import GraphState
from src.utils.ingestion_helper import (
    sanitize_git_url,
    extract_zip,
    new_job_id,
)

router = APIRouter(prefix="/ingest", tags=["ingestion"])

class GitRepoRequest(BaseModel):
    """Payload for ingesting a project from a Git repository URL."""

    repo_url: HttpUrl
    visibility: Literal["public", "private"]
    access_token: Optional[str] = None

    @field_validator("access_token")
    @classmethod
    def _strip_token(cls, v: Optional[str]) -> Optional[str]:
        # Normalize empty/whitespace tokens to None so the check below works.
        if v is None:
            return None
        v = v.strip()
        return v or None

    @model_validator(mode="after")
    def _require_token_for_private(self) -> "GitRepoRequest":
        if self.visibility == "private" and not self.access_token:
            raise ValueError("Access Token is required for private repositories.")
        return self


class GitRepoResponse(BaseModel):
    """Response after the git repo is ingested and analyzed by the pipeline."""
    message: str
    job_id: str
    visibility: str
    repo_name: str
    clone_path: str
    project_snapshot: dict
    code_index: dict
    section_plan: dict


class FileUploadResponse(BaseModel):
    """Response after the zip is extracted and analyzed by the pipeline."""
    message: str
    job_id: str
    project_name: str
    extract_path: str
    project_snapshot: dict
    code_index: dict
    section_plan: dict


@router.post(
    "/git-repo",
    status_code=status.HTTP_201_CREATED,
    response_model=GitRepoResponse,
)
async def ingest_git_repo(payload: GitRepoRequest) -> GitRepoResponse:
    """
    Ingest and analyze a project from a Git repository URL.

    Runs the LangGraph pipeline: IngestionAgent (clone + scan) ->
    CodeUnderstandingAgent (summaries + signals) -> PlannerAgent (section
    plan). Returns the resulting project_snapshot, code_index, and
    section_plan.
    """
    # Only pass a token when the repo is private.
    token = payload.access_token if payload.visibility == "private" else None

    # Each ingestion gets its own job folder: temp/jobs/{job_id}/.
    job_id = new_job_id()
    clean_url = sanitize_git_url(str(payload.repo_url))
    repo_name = clean_url.rstrip("/").split("/")[-1].removesuffix(".git")

    # The IngestionAgent clones inside the graph using this metadata.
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
    state = run_pipeline(state)
    _raise_first_error(state)

    return GitRepoResponse(
        message="Repository cloned and analyzed successfully.",
        job_id=job_id,
        visibility=payload.visibility,
        repo_name=repo_name,
        clone_path=state.source_path,
        project_snapshot=state.project_snapshot,
        code_index=state.code_index,
        section_plan=state.section_plan,
    )


@router.post(
    "/file-upload",
    status_code=status.HTTP_201_CREATED,
    response_model=FileUploadResponse,
)
async def upload_file(file: UploadFile = File(...)) -> FileUploadResponse:
    """
    Ingest a project from an uploaded zip file.

    Flow:
      1. Validate it's a .zip within the size limit.
      2. Extract into a unique temp folder (same location as git clones)
         so downstream steps are source-agnostic.
    """
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise InvalidZipFileException("Uploaded file must be a .zip archive.")

    # Read the upload and enforce the size limit before extracting.
    contents = await file.read()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(contents) > max_bytes:
        raise InvalidZipFileException(
            f"Zip file exceeds the {settings.MAX_UPLOAD_SIZE_MB}MB limit."
        )

    # Each ingestion gets its own job folder: temp/jobs/{job_id}/.
    # Extract here (we hold the bytes), then let the graph scan + analyze.
    job_id = new_job_id()
    extract_path = extract_zip(contents, file.filename, job_id)
    # Project name = the zip's base filename without extension.
    project_name = os.path.splitext(os.path.basename(file.filename))[0]

    state = GraphState(
        source_type="zip",
        source_path=extract_path,
        job_id=job_id,
        ingestion_meta={"job_id": job_id, "project_name": project_name},
    )
    state = run_pipeline(state)
    _raise_first_error(state)

    return FileUploadResponse(
        message="Zip file extracted and analyzed successfully.",
        job_id=job_id,
        project_name=project_name,
        extract_path=extract_path,
        project_snapshot=state.project_snapshot,
        code_index=state.code_index,
        section_plan=state.section_plan,
    )


def _raise_first_error(state: GraphState) -> None:
    """
    Surface a pipeline error as an HTTP error.

    Ingestion errors (bad clone, auth) are fatal -> re-raise. Per-file summary
    errors from CodeUnderstandingAgent are non-fatal and left in state.errors.
    """
    from src.core.exceptions import (
        PrivateRepoAuthException,
        RepoCloneException,
        InvalidGitUrlException,
    )

    for err in state.errors:
        if err.get("agent") == "IngestionAgent":
            etype = err.get("type", "")
            msg = err.get("error", "Ingestion failed.")
            if etype == "PrivateRepoAuthException":
                raise PrivateRepoAuthException()
            if etype == "InvalidGitUrlException":
                raise InvalidGitUrlException(msg)
            raise RepoCloneException(msg)
