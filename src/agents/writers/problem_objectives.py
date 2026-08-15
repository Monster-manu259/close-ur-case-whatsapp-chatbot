"""
ProblemObjectivesAgent — Sections 4 & 5 (CLAUDE.md §6.5).

Problem Statement and Objectives are drafted in ONE call because the
objectives must answer the stated problem; generating them independently makes
them drift apart. This is the one writer that produces two sections, so it
implements run() directly instead of using the single-section base.
"""

from __future__ import annotations

import re

from src.agents.base_agent import BaseAgent
from src.agents.section_context import build_context
from src.agents.writers.base_writer import project_name_of
from src.models.graph_state import GraphState
from src.models.sections import (
    OBJECTIVES,
    PROBLEM_STATEMENT,
    STATUS_DRAFTED,
    new_section_record,
)
from src.prompts.sections import (
    problem_objectives_user_prompt,
    section_system_prompt,
)

_PROBLEM_MARKER = "<<<PROBLEM_STATEMENT>>>"
_OBJECTIVES_MARKER = "<<<OBJECTIVES>>>"


class ProblemObjectivesAgent(BaseAgent):
    """Drafts Problem Statement and Objectives together."""

    #: Both sections this agent is responsible for.
    section_ids = [PROBLEM_STATEMENT, OBJECTIVES]

    def __init__(self):
        super().__init__(model_tier="medium")

    def run(self, state: GraphState) -> GraphState:
        records = {
            sid: dict(state.sections.get(sid) or new_section_record())
            for sid in self.section_ids
        }
        try:
            # Either section failing sends the pair back, so merge both notes.
            notes = "\n".join(
                f"[{sid}] {records[sid]['verification_notes']}"
                for sid in self.section_ids
                if records[sid].get("verification_notes")
            )
            prompt = problem_objectives_user_prompt(
                project_name=project_name_of(state),
                context=build_context(PROBLEM_STATEMENT, state),
                correction_notes=notes,
            )
            raw = self.call_llm(prompt, system=section_system_prompt(PROBLEM_STATEMENT))
            problem, objectives = self._split(raw)

            records[PROBLEM_STATEMENT].update(
                {"draft": problem, "status": STATUS_DRAFTED}
            )
            records[OBJECTIVES].update(
                {"draft": objectives, "status": STATUS_DRAFTED}
            )
            state.sections = {**state.sections, **records}
        except Exception as exc:  # noqa: BLE001 - capture, don't crash the graph
            return self.handle_error(state, exc)
        return state

    # ------------------------------------------------------------------ #
    @staticmethod
    def _split(raw: str) -> tuple[str, str]:
        """
        Split the marked response into (problem_statement, objectives).

        If the model dropped the markers, fall back to the last bulleted block
        as the objectives. If even that fails, objectives comes back empty —
        the verifier rejects empty drafts, so the retry loop self-corrects
        rather than shipping a malformed section.
        """
        text = (raw or "").strip()
        if _OBJECTIVES_MARKER in text:
            head, _, objectives = text.partition(_OBJECTIVES_MARKER)
            problem = head.replace(_PROBLEM_MARKER, "").strip()
            return problem, objectives.strip()

        # Fallback: treat a trailing run of bullet lines as the objectives.
        match = re.search(r"\n(?=[-*+]\s|\d+\.\s)", text)
        if match:
            return text[: match.start()].strip(), text[match.start():].strip()
        return text.replace(_PROBLEM_MARKER, "").strip(), ""
