"""OverviewAgent — Section 3, Project Overview (CLAUDE.md §6.5)."""

from __future__ import annotations

from src.agents.writers.base_writer import SectionWriterAgent
from src.models.sections import OVERVIEW


class OverviewAgent(SectionWriterAgent):
    """Synthesizes 'what is this project' from the whole code index."""

    section_id = OVERVIEW

    def __init__(self):
        # Broad synthesis across every file summary -> mid tier.
        super().__init__(model_tier="medium")
