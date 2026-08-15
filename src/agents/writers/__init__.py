"""
Section drafting agents (CLAUDE.md §6.4 - §6.5).

`SimpleSectionWriterAgent` is reusable across the four fact-based sections;
the rest get one dedicated class each because their reasoning and context
strategies genuinely differ.
"""

from src.agents.writers.api_docs import ApiDocsAgent
from src.agents.writers.architecture import ArchitectureAgent
from src.agents.writers.ai_ml import AiMlAgent
from src.agents.writers.database_design import DatabaseDesignAgent
from src.agents.writers.features import FeaturesAgent
from src.agents.writers.overview import OverviewAgent
from src.agents.writers.problem_objectives import ProblemObjectivesAgent
from src.agents.writers.simple_section_writer import SimpleSectionWriterAgent

__all__ = [
    "ApiDocsAgent",
    "ArchitectureAgent",
    "AiMlAgent",
    "DatabaseDesignAgent",
    "FeaturesAgent",
    "OverviewAgent",
    "ProblemObjectivesAgent",
    "SimpleSectionWriterAgent",
]
