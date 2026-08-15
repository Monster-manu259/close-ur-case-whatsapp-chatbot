"""ArchitectureAgent — Section 7, System Architecture (CLAUDE.md §6.5)."""

from __future__ import annotations

from src.agents.writers.base_writer import SectionWriterAgent
from src.models.sections import ARCHITECTURE


class ArchitectureAgent(SectionWriterAgent):
    """
    Turns the dependency graph into a components-and-data-flow narrative.

    Reasons over the connection map rather than restating file summaries, so
    it gets the largest model tier.
    """

    section_id = ARCHITECTURE

    def __init__(self):
        super().__init__(model_tier="large")
