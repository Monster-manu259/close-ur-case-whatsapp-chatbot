"""
PlannerAgent — decides which sections apply and their write order (CLAUDE.md §6.3).

Reads state.code_index (built by CodeUnderstandingAgent) and produces
state.section_plan: a decision for every section in the 14-section template,
driven entirely by the DB/ML signals CodeUnderstandingAgent already computed.
No new reasoning over raw code is needed, so this agent makes no LLM calls
(CLAUDE.md §9 rule of thumb: deterministic lookup -> mechanical).

Output -> state.section_plan
    {
      "sections": { section_id: bool },   # which of the 14 sections apply
      "parallel_group": [section_id, ...],# drafting work that can fan out
      "summary_group": [section_id, ...], # Abstract + TOC; wait for the fan-in
    }
"""

from __future__ import annotations

from src.agents.base_agent import BaseAgent
from src.models.graph_state import GraphState
from src.models.sections import (
    ALWAYS_ON_SECTIONS,
    CONDITIONAL_SECTIONS,
    SUMMARY_SECTIONS,
    new_section_record,
)


class PlannerAgent(BaseAgent):
    """Builds section_plan from code_index signals. No LLM calls."""

    def __init__(self):
        # Applicability is a deterministic lookup on already-computed signals,
        # not a judgment call -> mechanical, like IngestionAgent.
        super().__init__(uses_llm=False)

    def run(self, state: GraphState) -> GraphState:
        try:
            frameworks = (state.code_index or {}).get("detected_frameworks", {})

            sections: dict[str, bool] = {sid: True for sid in SUMMARY_SECTIONS}
            for section_id in ALWAYS_ON_SECTIONS:
                sections[section_id] = True
            for section_id, flag_key in CONDITIONAL_SECTIONS.items():
                sections[section_id] = bool(
                    frameworks.get(flag_key, {}).get("detected")
                )

            # Drafting work fans out in parallel; Abstract/TOC have a hard
            # dependency edge and always wait for that fan-in (CLAUDE.md §7).
            parallel_group = [
                section_id
                for section_id in ALWAYS_ON_SECTIONS + list(CONDITIONAL_SECTIONS)
                if sections[section_id]
            ]

            state.section_plan = {
                "sections": sections,
                "parallel_group": parallel_group,
                "summary_group": list(SUMMARY_SECTIONS),
            }

            # Seed the working area so writers/verifier always find a record.
            state.sections = {
                section_id: new_section_record()
                for section_id, applies in sections.items()
                if applies
            }
        except Exception as exc:  # noqa: BLE001 - capture, don't crash the graph
            return self.handle_error(state, exc)
        return state
