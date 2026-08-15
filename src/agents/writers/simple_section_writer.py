"""
SimpleSectionWriterAgent — REUSABLE, called 4x (CLAUDE.md §6.4).

Handles Tech Stack, Folder Structure, Installation Guide, and Configuration.
These are fact-based sections that share one drafting pattern: take the
relevant slice of code_index, restate it accurately. Same class, different
section_id per call — do NOT split this into four classes (CLAUDE.md §10).
"""

from __future__ import annotations

from src.agents.writers.base_writer import SectionWriterAgent
from src.models.sections import (
    CONFIGURATION,
    FOLDER_STRUCTURE,
    INSTALLATION_GUIDE,
    TECH_STACK,
)

#: The four sections this one class covers.
SIMPLE_SECTIONS = [TECH_STACK, FOLDER_STRUCTURE, INSTALLATION_GUIDE, CONFIGURATION]


class SimpleSectionWriterAgent(SectionWriterAgent):
    """One class, four sections, parameterized by section_id."""

    def __init__(self, section_id: str):
        if section_id not in SIMPLE_SECTIONS:
            raise ValueError(
                f"SimpleSectionWriterAgent does not handle '{section_id}'. "
                f"Expected one of: {', '.join(SIMPLE_SECTIONS)}"
            )
        # Fact restatement, not open reasoning -> cheapest tier is enough.
        super().__init__(section_id=section_id, model_tier="small")
        self.name = f"SimpleSectionWriterAgent[{section_id}]"
