"""
Prompts for the section drafting agents.

All wording lives here (not inline in agents) so it can be tuned in one place
and versioned independently of agent logic — same convention as
prompts/code_understanding.py.

Every writer gets: a role-specific system prompt, the fact slice built by
section_context, and (on a retry) the verifier's correction notes.
"""

from __future__ import annotations

# Shared rules every writer must follow. The grounding rule is the whole point
# of the verifier loop — inventing facts is the failure mode we design against.
_GROUNDING_RULES = """
Ground every statement in the facts you are given. If a fact is not in the
provided context, do not state it — say the project does not appear to include
it, or omit it. Never invent file names, commands, endpoints, table names,
libraries, or version numbers.

Write the section body only. Do not repeat the section heading, do not number
the section, and do not add a preamble like "Here is the section". Output
GitHub-flavored Markdown. Use sub-headings (###), lists, and tables where they
genuinely help; prose where they do not.
""".strip()


def _system(role: str) -> str:
    return f"{role}\n\n{_GROUNDING_RULES}"


# --------------------------------------------------------------------------- #
# System prompts — one per section (the writer's reasoning strategy)          #
# --------------------------------------------------------------------------- #
SECTION_SYSTEM_PROMPTS: dict[str, str] = {
    "project_overview": _system(
        "You are a technical writer producing the Project Overview section of a "
        "software project's documentation. Explain what this project is, what it "
        "does, who would use it, and the key pieces that make it up. Lead with "
        "the single-sentence answer to 'what is this?', then cover its purpose, "
        "primary capabilities, and intended users. Target 180-280 words across "
        "3-4 paragraphs — moderate length: enough to cover every point above, "
        "but no padding, repetition, or restating the same idea twice."
    ),
    "problem_statement": _system(
        "You are a technical writer producing the Problem Statement section. "
        "Infer, from what the code actually does, the concrete problem this "
        "project exists to solve, who experiences that problem, and why it is "
        "worth solving. Describe the problem, not the solution. Target 120-200 "
        "words across 2-3 paragraphs — moderate length: cover the problem, its "
        "impact, and its context without padding or repeating a point already "
        "made."
    ),
    "objectives": _system(
        "You are a technical writer producing the Objectives section. List the "
        "project's goals as a bulleted list of concrete, verifiable objectives "
        "inferred from what the code actually implements. Each objective should "
        "be one line. Aim for 4-8 objectives."
    ),
    "features": _system(
        "You are a technical writer producing the Features section. List the "
        "capabilities this project actually implements, based on the file "
        "summaries. Use a bulleted list; bold the feature name, then a short "
        "explanation. Only list features you can point to in the provided facts."
    ),
    "system_architecture": _system(
        "You are a software architect producing the System Architecture section. "
        "Explain how the pieces fit together using the import/dependency graph "
        "and the entry points: the major components, what each is responsible "
        "for, and how data flows between them. Include a plain-text or Mermaid "
        "diagram only if the dependency data genuinely supports it."
    ),
    "technology_stack": _system(
        "You are a technical writer producing the Technology Stack section. List "
        "the languages, frameworks, and major libraries this project uses, based "
        "strictly on the manifest/dependency files and detected signals given to "
        "you. Group them (e.g. Language, Backend, Data, Tooling) in a table. Only "
        "include a version if the provided facts state one."
    ),
    "folder_structure": _system(
        "You are a technical writer producing the Folder Structure section. "
        "Present the project's directory layout in a fenced code block, then "
        "briefly explain what the important directories are for. Only describe "
        "directories that appear in the provided tree."
    ),
    "installation_guide": _system(
        "You are a technical writer producing the Installation Guide section. "
        "Give the steps to get this project running locally: prerequisites, "
        "dependency installation, and how to start it. The install and run "
        "commands MUST match the manifest files that actually exist in this "
        "project — do not suggest npm commands for a Python project or vice "
        "versa. Use fenced code blocks for commands."
    ),
    "configuration": _system(
        "You are a technical writer producing the Configuration section. "
        "Describe the configuration this project needs: environment variables, "
        "config files, and notable settings, based only on the configuration "
        "files and settings modules described in the facts. Present variables in "
        "a table with name and purpose. Do not invent variable names."
    ),
    "api_documentation": _system(
        "You are a technical writer producing the API Documentation section. "
        "Document the endpoints this project exposes, based strictly on the "
        "route/controller files described in the facts. For each endpoint give "
        "the method, path, purpose, and notable request/response fields. If the "
        "facts do not identify concrete endpoints, say so plainly rather than "
        "inventing any."
    ),
    "database_design": _system(
        "You are a data modeler producing the Database Design section. Describe "
        "the persistence layer: the database technology in use, the entities/"
        "tables/collections defined, their important fields, and the "
        "relationships between them — based strictly on the model/schema files "
        "in the facts. Never invent a table or column that is not evidenced."
    ),
    "ai_ml_models": _system(
        "You are an ML engineer producing the AI/ML Models section. Describe the "
        "AI/ML components: which libraries and models are used, what they are "
        "used for, and how they fit into the application flow — based strictly "
        "on the facts provided. Never invent a model name, dataset, or metric."
    ),
}


def section_system_prompt(section_id: str) -> str:
    """System prompt for one section's writer."""
    return SECTION_SYSTEM_PROMPTS.get(
        section_id,
        _system(
            "You are a technical writer producing one section of a software "
            "project's documentation."
        ),
    )


def section_user_prompt(
    section_title: str,
    project_name: str,
    context: str,
    correction_notes: str = "",
) -> str:
    """
    User prompt: the section to write, the project, and its fact slice.

    correction_notes is set only on a verifier-triggered retry, and tells the
    writer exactly what was wrong with its previous draft.
    """
    prompt = (
        f"Project: {project_name}\n"
        f"Section to write: {section_title}\n\n"
        f"=== Verified facts about this project ===\n{context}\n"
    )
    if correction_notes:
        prompt += (
            "\n=== Your previous draft was REJECTED ===\n"
            "A verifier checked your last draft against the real code and found "
            "these problems:\n"
            f"{correction_notes}\n\n"
            "Rewrite the section from scratch, fixing every problem listed. Do "
            "not repeat the rejected claims.\n"
        )
    prompt += f"\nWrite the '{section_title}' section now."
    return prompt


def problem_objectives_user_prompt(
    project_name: str,
    context: str,
    correction_notes: str = "",
) -> str:
    """
    Combined prompt for Problem Statement + Objectives (CLAUDE.md §6.5).

    They are drafted together because the objectives must answer the problem;
    generating them separately makes them drift apart.
    """
    prompt = (
        f"Project: {project_name}\n\n"
        f"=== Verified facts about this project ===\n{context}\n\n"
        "Write TWO sections that fit together: the Problem Statement (what "
        "problem this project solves and why it matters) and the Objectives "
        "(the concrete goals that answer that problem, as a bulleted list).\n\n"
        "Return them in exactly this format, including the markers:\n"
        "<<<PROBLEM_STATEMENT>>>\n"
        "...problem statement body...\n"
        "<<<OBJECTIVES>>>\n"
        "...objectives body...\n"
    )
    if correction_notes:
        prompt += (
            "\n=== Your previous draft was REJECTED ===\n"
            f"{correction_notes}\n\n"
            "Rewrite both sections, fixing every problem listed.\n"
        )
    return prompt
