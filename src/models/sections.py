"""
The fixed 14-section document template (CLAUDE.md §3).

Single source of truth for section ids, titles, and numbering. Planner,
writers, verifier, summary, and assemble_document all read from here so the
order and numbering can never drift between stages.

Sections 13 and 14 are conditional — they only apply when
CodeUnderstandingAgent detected a database / ML signal.
"""

from __future__ import annotations

# --- Section ids ---------------------------------------------------------- #
ABSTRACT = "abstract"
TABLE_OF_CONTENTS = "table_of_contents"
OVERVIEW = "project_overview"
PROBLEM_STATEMENT = "problem_statement"
OBJECTIVES = "objectives"
FEATURES = "features"
ARCHITECTURE = "system_architecture"
TECH_STACK = "technology_stack"
FOLDER_STRUCTURE = "folder_structure"
INSTALLATION_GUIDE = "installation_guide"
CONFIGURATION = "configuration"
API_DOCUMENTATION = "api_documentation"
DATABASE_DESIGN = "database_design"
AI_ML_MODELS = "ai_ml_models"

# --- Canonical order: (number, id, title). Never reorder or renumber. ------ #
SECTION_ORDER: list[tuple[int, str, str]] = [
    (1, ABSTRACT, "Abstract"),
    (2, TABLE_OF_CONTENTS, "Table of Contents"),
    (3, OVERVIEW, "Project Overview"),
    (4, PROBLEM_STATEMENT, "Problem Statement"),
    (5, OBJECTIVES, "Objectives"),
    (6, FEATURES, "Features"),
    (7, ARCHITECTURE, "System Architecture"),
    (8, TECH_STACK, "Technology Stack"),
    (9, FOLDER_STRUCTURE, "Folder Structure"),
    (10, INSTALLATION_GUIDE, "Installation Guide"),
    (11, CONFIGURATION, "Configuration"),
    (12, API_DOCUMENTATION, "API Documentation"),
    (13, DATABASE_DESIGN, "Database Design"),
    (14, AI_ML_MODELS, "AI/ML Models"),
]

SECTION_TITLES: dict[str, str] = {sid: title for _, sid, title in SECTION_ORDER}
SECTION_NUMBERS: dict[str, int] = {sid: num for num, sid, _ in SECTION_ORDER}

# Sections 1-2 are written last by SummaryAgent, after everything else is
# verified (CLAUDE.md §6.7).
SUMMARY_SECTIONS = [ABSTRACT, TABLE_OF_CONTENTS]

# Sections 3-12 always apply, whatever the project looks like.
ALWAYS_ON_SECTIONS = [
    OVERVIEW,
    PROBLEM_STATEMENT,
    OBJECTIVES,
    FEATURES,
    ARCHITECTURE,
    TECH_STACK,
    FOLDER_STRUCTURE,
    INSTALLATION_GUIDE,
    CONFIGURATION,
    API_DOCUMENTATION,
]

# Section id -> the detected_frameworks flag that gates it.
CONDITIONAL_SECTIONS: dict[str, str] = {
    DATABASE_DESIGN: "database",
    AI_ML_MODELS: "ml",
}

# Sections the SummaryAgent summarizes; it may only read these once VERIFIED.
SUMMARY_DEPENDENCIES = [PROBLEM_STATEMENT, OBJECTIVES, FEATURES]

# --- Section status values (state.sections[id]["status"]) ------------------ #
STATUS_PENDING = "pending"
STATUS_DRAFTED = "drafted"
STATUS_VERIFIED = "verified"
STATUS_NEEDS_REVISION = "needs_revision"
STATUS_NEEDS_HUMAN_REVIEW = "needs_human_review"

# Statuses that mean "stop working on this section".
TERMINAL_STATUSES = {STATUS_VERIFIED, STATUS_NEEDS_HUMAN_REVIEW}


def new_section_record() -> dict:
    """A fresh section entry matching the GraphState.sections shape."""
    return {
        "draft": "",
        "status": STATUS_PENDING,
        "verification_notes": "",
        "retry_count": 0,
    }


def section_heading(section_id: str) -> str:
    """The numbered heading text, e.g. '3. Project Overview'."""
    return f"{SECTION_NUMBERS[section_id]}. {SECTION_TITLES[section_id]}"


def section_anchor(section_id: str) -> str:
    """
    GitHub-style anchor for a section heading, so TOC links resolve.

    Must stay in sync with section_heading() — both live here for that reason.
    """
    slug = section_heading(section_id).lower()
    slug = "".join(ch for ch in slug if ch.isalnum() or ch in " -")
    return slug.strip().replace(" ", "-")


def applicable_sections(section_plan: dict) -> list[str]:
    """Applicable section ids in canonical 1-14 order, skipping the rest."""
    flags = (section_plan or {}).get("sections", {}) or {}
    return [sid for _, sid, _ in SECTION_ORDER if flags.get(sid)]
