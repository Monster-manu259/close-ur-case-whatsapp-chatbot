"""
IngestionAgent — mechanical, no LLM calls (CLAUDE.md §6.1).

Normalizes the source (git clone OR zip extract) into the job folder, then
scans it into a structured snapshot. Combines: repo/zip normalization +
folder scan + entry-point detection.

Output -> state.project_snapshot

Expects these to be set on state before running:
  source_type   "git" | "zip"
  source_path   git URL (for git) OR the already-extracted path (for zip)
  job_id / access_token are read from state.ingestion_meta (see run()).
"""

from __future__ import annotations

import os

from src.agents.base_agent import BaseAgent
from src.models.graph_state import GraphState
from src.utils.ingestion_helper import clone_repo, sanitize_git_url
from src.utils.scanner import build_project_snapshot


class IngestionAgent(BaseAgent):
    """Turn a git URL or extracted zip into state.project_snapshot."""

    def __init__(self):
        # Purely mechanical: no LLM client needed.
        super().__init__(uses_llm=False)

    def run(self, state: GraphState) -> GraphState:
        try:
            root = self._resolve_root(state)
            snapshot = build_project_snapshot(root)
            # The job folder is named after job_id, not the repo/zip — carry the
            # human-facing name separately so downstream titles never show a
            # UUID (CLAUDE.md: project_snapshot is the single source of truth).
            project_name = (state.ingestion_meta or {}).get("project_name")
            if project_name:
                snapshot["project_name"] = project_name
                # file_tree's root node is named after the on-disk folder
                # (job_id) by scan_file_tree(); relabel it too so the rendered
                # Folder Structure section doesn't show a UUID as the root.
                file_tree = snapshot.get("file_tree")
                if isinstance(file_tree, dict):
                    file_tree["name"] = project_name
            state.project_snapshot = snapshot
            # Keep source_path pointing at the on-disk project root.
            state.source_path = root
        except Exception as exc:  # noqa: BLE001 - capture, don't crash the graph
            return self.handle_error(state, exc)
        return state

    def _resolve_root(self, state: GraphState) -> str:
        """
        Return the on-disk project root for this job.

        - git: clone the (sanitized) URL into the job folder.
        - zip: source_path already points at the extracted folder (the endpoint
          extracts before invoking the graph), so use it directly.
        """
        meta = state.ingestion_meta or {}

        if state.source_type == "git":
            job_id = meta.get("job_id")
            if not job_id:
                raise ValueError("ingestion_meta.job_id is required for git sources.")
            clean_url = sanitize_git_url(state.source_path)
            token = meta.get("access_token")
            return clone_repo(clean_url, job_id, token)

        if state.source_type == "zip":
            if not state.source_path or not os.path.isdir(state.source_path):
                raise ValueError("source_path must be the extracted zip folder.")
            return state.source_path

        raise ValueError(f"Unknown source_type '{state.source_type}'.")
