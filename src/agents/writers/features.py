"""FeaturesAgent — Section 6, Features (CLAUDE.md §6.5)."""

from __future__ import annotations

from src.agents.writers.base_writer import SectionWriterAgent
from src.models.sections import FEATURES


class FeaturesAgent(SectionWriterAgent):
    """Enumerates capabilities the code actually implements."""

    section_id = FEATURES

    def __init__(self):
        super().__init__(model_tier="medium")
