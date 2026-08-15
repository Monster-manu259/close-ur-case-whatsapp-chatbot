"""
Writer task registry — maps drafting work to graph nodes.

A *task* is one drafting-agent invocation. It usually covers one section, but
ProblemObjectivesAgent covers two (they are drafted together, CLAUDE.md §6.5),
so the unit the graph schedules and retries is the task, not the section.

Keeping this table separate from the agents themselves lets pipeline.py build
draft/verify node pairs generically instead of hand-wiring eleven branches.
"""

from __future__ import annotations

from collections.abc import Callable

from src.agents.base_agent import BaseAgent
from src.agents.writers import (
    AiMlAgent,
    ApiDocsAgent,
    ArchitectureAgent,
    DatabaseDesignAgent,
    FeaturesAgent,
    OverviewAgent,
    ProblemObjectivesAgent,
    SimpleSectionWriterAgent,
)
from src.models.sections import (
    AI_ML_MODELS,
    API_DOCUMENTATION,
    ARCHITECTURE,
    CONFIGURATION,
    DATABASE_DESIGN,
    FEATURES,
    FOLDER_STRUCTURE,
    INSTALLATION_GUIDE,
    OBJECTIVES,
    OVERVIEW,
    PROBLEM_STATEMENT,
    TECH_STACK,
)


def _simple(section_id: str) -> Callable[[], BaseAgent]:
    """One SimpleSectionWriterAgent bound to a section (CLAUDE.md §6.4)."""
    return lambda: SimpleSectionWriterAgent(section_id)


#: task_id -> {"sections": [...], "factory": () -> BaseAgent}
WRITER_TASKS: dict[str, dict] = {
    "overview": {"sections": [OVERVIEW], "factory": OverviewAgent},
    "problem_objectives": {
        # One agent, two sections — retried together as a unit.
        "sections": [PROBLEM_STATEMENT, OBJECTIVES],
        "factory": ProblemObjectivesAgent,
    },
    "features": {"sections": [FEATURES], "factory": FeaturesAgent},
    "architecture": {"sections": [ARCHITECTURE], "factory": ArchitectureAgent},
    "api_documentation": {"sections": [API_DOCUMENTATION], "factory": ApiDocsAgent},
    "database_design": {"sections": [DATABASE_DESIGN], "factory": DatabaseDesignAgent},
    "ai_ml_models": {"sections": [AI_ML_MODELS], "factory": AiMlAgent},
    # The four fact-based sections all reuse SimpleSectionWriterAgent.
    "technology_stack": {"sections": [TECH_STACK], "factory": _simple(TECH_STACK)},
    "folder_structure": {
        "sections": [FOLDER_STRUCTURE],
        "factory": _simple(FOLDER_STRUCTURE),
    },
    "installation_guide": {
        "sections": [INSTALLATION_GUIDE],
        "factory": _simple(INSTALLATION_GUIDE),
    },
    "configuration": {"sections": [CONFIGURATION], "factory": _simple(CONFIGURATION)},
}


def draft_node_name(task_id: str) -> str:
    return f"draft__{task_id}"


def verify_node_name(task_id: str) -> str:
    return f"verify__{task_id}"


def tasks_for_sections(section_ids: list[str]) -> list[str]:
    """Task ids that own at least one of the given sections."""
    wanted = set(section_ids)
    return [
        task_id
        for task_id, task in WRITER_TASKS.items()
        if wanted.intersection(task["sections"])
    ]
