"""DatabaseDesignAgent — Section 13, conditional (CLAUDE.md §6.5)."""

from __future__ import annotations

from src.agents.writers.base_writer import SectionWriterAgent
from src.models.sections import DATABASE_DESIGN


class DatabaseDesignAgent(SectionWriterAgent):
    """
    Documents entities/tables and their relationships.

    Only runs when PlannerAgent flagged a database — the graph skips this node
    entirely otherwise, so no LLM call is wasted (CLAUDE.md §7).
    """

    section_id = DATABASE_DESIGN

    def __init__(self):
        super().__init__(model_tier="medium")
