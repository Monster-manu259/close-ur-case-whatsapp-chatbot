"""
SummaryAgent — Sections 1 & 2, runs last among content agents (CLAUDE.md §6.7).

Writes the Abstract and the Table of Contents. It reads ONLY already-verified
Problem Statement, Objectives, and Features content — never a draft that the
verifier rejected or never saw — so the Abstract cannot inherit a
hallucination the loop was built to catch.

The Abstract is genuine summarization (one LLM call). The Table of Contents is
a list of the sections that survived planning, so it is built mechanically —
no LLM call is spent on it.
"""

from __future__ import annotations

from src.agents.base_agent import BaseAgent
from src.agents.writers.base_writer import project_name_of
from src.models.graph_state import GraphState
from src.models.sections import (
    ABSTRACT,
    SECTION_TITLES,
    STATUS_VERIFIED,
    SUMMARY_DEPENDENCIES,
    SUMMARY_SECTIONS,
    TABLE_OF_CONTENTS,
    applicable_sections,
    new_section_record,
    section_anchor,
    section_heading,
)
from src.prompts.summary import abstract_system, abstract_user_prompt


class SummaryAgent(BaseAgent):
    """Produces the Abstract (LLM) and the Table of Contents (mechanical)."""

    def __init__(self):
        super().__init__(model_tier="medium")

    def run(self, state: GraphState) -> GraphState:
        records = {
            sid: dict(state.sections.get(sid) or new_section_record())
            for sid in SUMMARY_SECTIONS
        }
        try:
            records[TABLE_OF_CONTENTS].update(
                {
                    "draft": self._build_toc(state),
                    "status": STATUS_VERIFIED,  # mechanical: nothing to fact-check
                    "verification_notes": "",
                }
            )
            records[ABSTRACT].update(
                {"draft": self._write_abstract(state), "status": STATUS_VERIFIED}
            )
            state.sections = {**state.sections, **records}
        except Exception as exc:  # noqa: BLE001 - capture, don't crash the graph
            return self.handle_error(state, exc)
        return state

    # ------------------------------------------------------------------ #
    def _write_abstract(self, state: GraphState) -> str:
        """Summarize the verified Problem/Objectives/Features sections."""
        verified = {
            SECTION_TITLES[sid]: (state.sections.get(sid) or {}).get("draft", "")
            for sid in SUMMARY_DEPENDENCIES
            if (state.sections.get(sid) or {}).get("status") == STATUS_VERIFIED
        }
        if not verified:
            # Nothing trustworthy to summarize; say so rather than invent one.
            return (
                "_Abstract unavailable: none of the source sections "
                "(Problem Statement, Objectives, Features) passed verification._"
            )
        return self.call_llm(
            abstract_user_prompt(project_name_of(state), verified),
            system=abstract_system(),
        )

    @staticmethod
    def _build_toc(state: GraphState) -> str:
        """Link list of the sections that actually made it into this document."""
        lines = []
        for section_id in applicable_sections(state.section_plan):
            if section_id in SUMMARY_SECTIONS:
                continue  # the TOC does not list itself or the Abstract above it
            lines.append(
                f"{section_heading(section_id).split('.')[0]}. "
                f"[{SECTION_TITLES[section_id]}](#{section_anchor(section_id)})"
            )
        return "\n".join(lines) if lines else "_No sections were generated._"
