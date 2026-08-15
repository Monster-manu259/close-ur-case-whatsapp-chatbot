"""ApiDocsAgent — Section 12, API Documentation (CLAUDE.md §6.5)."""

from __future__ import annotations

from src.agents.writers.base_writer import SectionWriterAgent
from src.models.sections import API_DOCUMENTATION


class ApiDocsAgent(SectionWriterAgent):
    """
    Documents endpoints from the route/controller slice only.

    Fabricated endpoints are a headline failure mode (CLAUDE.md §10), so this
    agent is deliberately scoped to route-ish files and is always verified.
    """

    section_id = API_DOCUMENTATION

    def __init__(self):
        super().__init__(model_tier="medium")
