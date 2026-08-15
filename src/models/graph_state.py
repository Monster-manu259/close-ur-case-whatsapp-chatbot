"""
GraphState — the single shared state object for the agent pipeline.

Every agent reads from and writes to this one Pydantic model (CLAUDE.md §5).
Do not create parallel state objects; everything flows through here.

`sections` and `errors` carry LangGraph reducers because the section drafting
agents fan out in parallel (CLAUDE.md §7). Without a reducer, two branches
writing the same key in one superstep raise InvalidUpdateError. The reducers
merge per-section records and concatenate error lists instead — the schema
itself is unchanged.
"""

from __future__ import annotations

import operator
from typing import Annotated

from pydantic import BaseModel, Field


def merge_sections(left: dict, right: dict) -> dict:
    """
    Merge parallel section updates.

    Deep-merges one level so a node returning a partial record (e.g. only
    {"status": ...}) never clobbers fields written by an earlier node.
    """
    merged = dict(left or {})
    for section_id, record in (right or {}).items():
        existing = merged.get(section_id)
        if isinstance(record, dict) and isinstance(existing, dict):
            merged[section_id] = {**existing, **record}
        else:
            merged[section_id] = record
    return merged


class GraphState(BaseModel):
    """Shared state passed between all agents in the LangGraph pipeline."""

    # --- Input (set at ingestion) ---
    source_type: str = ""           # "git" | "zip"
    source_path: str = ""           # git URL (git) or extracted path (zip)
    job_id: str = ""                # names the temp/jobs/{job_id}/ working folder

    # Transient ingestion inputs not part of the persisted doc state, e.g.
    # {"job_id": ..., "access_token": ...}. Kept out of project_snapshot so
    # secrets never land in the snapshot/output.
    ingestion_meta: dict = Field(default_factory=dict)

    # --- IngestionAgent output ---
    # file_tree, languages, project_type, sub_projects, entry_points, size_stats
    project_snapshot: dict = Field(default_factory=dict)

    # --- CodeUnderstandingAgent output ---
    # file_summaries, dependency_graph, detected_frameworks (db/ml/api flags)
    code_index: dict = Field(default_factory=dict)

    # --- PlannerAgent output ---
    # { section_id: bool } -> which of the 14 sections apply
    section_plan: dict = Field(default_factory=dict)

    # --- Writer/Verifier working area ---
    # { section_id: { draft, status, verification_notes, retry_count } }
    sections: Annotated[dict, merge_sections] = Field(default_factory=dict)

    # --- assemble_document() output ---
    final_document: str = ""

    # --- Cross-agent error/log capture ---
    errors: Annotated[list, operator.add] = Field(default_factory=list)
