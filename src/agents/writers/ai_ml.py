"""AiMlAgent — Section 14, conditional (CLAUDE.md §6.5)."""

from __future__ import annotations

from src.agents.writers.base_writer import SectionWriterAgent
from src.models.sections import AI_ML_MODELS


class AiMlAgent(SectionWriterAgent):
    """
    Documents the AI/ML components and how they fit the application flow.

    Only runs when PlannerAgent flagged ML libraries/models (CLAUDE.md §7).
    """

    section_id = AI_ML_MODELS

    def __init__(self):
        super().__init__(model_tier="medium")
