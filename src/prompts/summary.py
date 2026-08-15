"""
Prompts for SummaryAgent (Abstract).

The Abstract runs last and summarizes only sections that already passed
verification (CLAUDE.md §6.7), so it can never inherit a hallucination that
the verifier would have caught.

The Table of Contents needs no prompt — it is built mechanically from the
final section list.
"""

from __future__ import annotations


def abstract_system() -> str:
    return (
        "You are a technical writer producing the Abstract for a software "
        "project's documentation. You are given the project's already-verified "
        "Problem Statement, Objectives, and Features sections.\n\n"
        "Write a single, self-contained abstract that tells a reader what this "
        "project is, the problem it solves, and what it can do. Target "
        "130-200 words — moderate length: touch every one of those three "
        "points, but do not pad, repeat a point, or drift into detail that "
        "belongs in the full sections. Use only information present in the "
        "sections you are given — introduce no new facts.\n\n"
        "Write the abstract body only: no heading, no numbering, no preamble, "
        "no bullet points. Plain prose."
    )


def abstract_user_prompt(project_name: str, verified_sections: dict[str, str]) -> str:
    blocks = "\n\n".join(
        f"=== {title} (verified) ===\n{body}"
        for title, body in verified_sections.items()
        if body.strip()
    )
    return (
        f"Project: {project_name}\n\n"
        f"{blocks or '(no verified source sections were available)'}\n\n"
        "Write the Abstract now."
    )
