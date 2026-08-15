"""
VerifierAgent — REUSABLE, runs for every section (CLAUDE.md §6.6).

Checks a drafted section against the same real code facts the writer was
given. Pass -> mark the section done. Fail -> record correction notes and send
it back to the originating writer, up to settings.MAX_SECTION_RETRIES, then
flag it for human review as the fallback.

One class for all sections, parameterized by section_id — not one verifier
per section.
"""

from __future__ import annotations

import json
import re

from src.agents.base_agent import BaseAgent
from src.agents.section_context import build_context
from src.config.settings import settings
from src.models.graph_state import GraphState
from src.models.sections import (
    SECTION_TITLES,
    STATUS_NEEDS_HUMAN_REVIEW,
    STATUS_NEEDS_REVISION,
    STATUS_VERIFIED,
    new_section_record,
)
from src.prompts.verifier import verifier_system, verifier_user_prompt

# Pulls the verdict out even when the model wraps its JSON in prose/fences.
_VERDICT_RE = re.compile(r'"verdict"\s*:\s*"(pass|fail)"', re.I)
_JSON_RE = re.compile(r"\{.*\}", re.S)


class VerifierAgent(BaseAgent):
    """Fact-checks one drafted section against the code index."""

    def __init__(self, section_id: str):
        self.section_id = section_id
        # Fact-checking is judgment work; use the standard drafting tier.
        super().__init__(name=f"VerifierAgent[{section_id}]", model_tier="medium")

    # ------------------------------------------------------------------ #
    def run(self, state: GraphState) -> GraphState:
        section_id = self.section_id
        record = dict(state.sections.get(section_id) or new_section_record())
        title = SECTION_TITLES.get(section_id, section_id)

        try:
            draft = (record.get("draft") or "").strip()
            if not draft:
                # No LLM call needed — an empty draft can never pass.
                record = self._fail(record, "The section draft was empty.")
            else:
                raw = self.call_llm(
                    verifier_user_prompt(
                        section_title=title,
                        draft=draft,
                        context=build_context(section_id, state),
                    ),
                    system=verifier_system(),
                )
                verdict, notes = self._parse(raw)
                if verdict == "pass":
                    record.update(
                        {"status": STATUS_VERIFIED, "verification_notes": ""}
                    )
                elif verdict == "fail":
                    record = self._fail(record, notes or "Draft did not match the code facts.")
                else:
                    # The verifier itself misbehaved. Don't burn the retry
                    # budget on an infrastructure problem — flag it instead.
                    raise ValueError(
                        f"Could not parse a verdict from the verifier response: {raw[:200]!r}"
                    )
        except Exception as exc:  # noqa: BLE001 - capture, don't crash the graph
            state = self.handle_error(state, exc)
            record.update(
                {
                    "status": STATUS_NEEDS_HUMAN_REVIEW,
                    "verification_notes": f"Verification could not be completed: {exc}",
                }
            )

        state.sections = {**state.sections, section_id: record}
        return state

    # ------------------------------------------------------------------ #
    @staticmethod
    def _fail(record: dict, notes: str) -> dict:
        """Record a rejection, escalating to human review once retries run out."""
        retry_count = int(record.get("retry_count") or 0) + 1
        exhausted = retry_count > settings.MAX_SECTION_RETRIES
        record.update(
            {
                "retry_count": retry_count,
                "verification_notes": notes,
                "status": (
                    STATUS_NEEDS_HUMAN_REVIEW if exhausted else STATUS_NEEDS_REVISION
                ),
            }
        )
        return record

    @staticmethod
    def _parse(raw: str) -> tuple[str | None, str]:
        """Extract (verdict, notes) from the model's JSON-ish response."""
        text = (raw or "").strip()

        # Preferred path: the whole response, or the first {...} block, is JSON.
        candidates = [text]
        block = _JSON_RE.search(text)
        if block:
            candidates.append(block.group(0))

        for candidate in candidates:
            try:
                data = json.loads(candidate)
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(data, dict):
                verdict = str(data.get("verdict", "")).strip().lower()
                if verdict in ("pass", "fail"):
                    return verdict, str(data.get("notes") or "")

        # Fallback: the verdict field survived even if the JSON did not.
        match = _VERDICT_RE.search(text)
        if match:
            return match.group(1).lower(), text
        return None, text
