"""
SectionWriterAgent — shared plumbing for every drafting agent.

Extends BaseAgent (CLAUDE.md §9: every agent must). Subclasses stay distinct
where it matters — their section, prompt, and context slice — while the
mechanical part (read correction notes, build the prompt, call the LLM, write
the section record) lives here once.

Drafting agents read only state.code_index / state.project_snapshot via
section_context, never raw code (CLAUDE.md §9).
"""

from __future__ import annotations

import os

from src.agents.base_agent import BaseAgent
from src.agents.section_context import build_context
from src.models.graph_state import GraphState
from src.models.sections import (
    SECTION_TITLES,
    STATUS_DRAFTED,
    new_section_record,
)
from src.prompts.sections import section_system_prompt, section_user_prompt


def project_name_of(state: GraphState) -> str:
    """
    Best-effort human name for the project being documented.

    Prefers the repo/zip name captured at ingestion time. Job folders are
    named after the random job_id, not the source, so falling back to
    basename(root_path) would show a UUID instead of the project name.
    """
    snapshot = state.project_snapshot or {}
    name = snapshot.get("project_name")
    if name:
        return name
    root = snapshot.get("root_path") or state.source_path
    if not root:
        return "this project"
    return os.path.basename(str(root).rstrip("/\\")) or "this project"


class SectionWriterAgent(BaseAgent):
    """Base for agents that draft exactly one section."""

    #: The section this agent writes. Subclasses must set it.
    section_id: str = ""

    def __init__(self, section_id: str | None = None, model_tier: str = "medium"):
        if section_id:
            self.section_id = section_id
        if not self.section_id:
            raise ValueError(f"{type(self).__name__} requires a section_id.")
        # Name the agent after its section so state.errors is traceable.
        super().__init__(name=type(self).__name__, model_tier=model_tier)

    # ------------------------------------------------------------------ #
    def run(self, state: GraphState) -> GraphState:
        section_id = self.section_id
        record = dict(state.sections.get(section_id) or new_section_record())
        try:
            draft = self._draft(state, record)
            record.update({"draft": draft, "status": STATUS_DRAFTED})
            state.sections = {**state.sections, section_id: record}
        except Exception as exc:  # noqa: BLE001 - capture, don't crash the graph
            return self.handle_error(state, exc)
        return state

    # ------------------------------------------------------------------ #
    def _draft(self, state: GraphState, record: dict) -> str:
        """Build the prompt for this section and return the LLM's draft."""
        title = SECTION_TITLES.get(self.section_id, self.section_id)
        prompt = section_user_prompt(
            section_title=title,
            project_name=project_name_of(state),
            context=build_context(self.section_id, state),
            # Present only on a verifier-triggered retry.
            correction_notes=record.get("verification_notes", ""),
        )
        return self.call_llm(prompt, system=section_system_prompt(self.section_id))
