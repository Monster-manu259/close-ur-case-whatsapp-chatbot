"""
Prompts for VerifierAgent.

The verifier is the guard against the failure mode this whole architecture
exists to prevent (CLAUDE.md §10): hallucinated install commands, fake API
routes, invented DB tables. It compares a drafted section against the real
code facts and returns a machine-readable verdict.
"""

from __future__ import annotations


def verifier_system() -> str:
    return (
        "You are a fact-checker for software documentation. You are given the "
        "REAL facts extracted from a codebase, and a drafted documentation "
        "section. Your job is to decide whether the draft is faithful to those "
        "facts.\n\n"
        "Reject the draft ONLY for real problems:\n"
        "  - It states a fact that contradicts the provided facts.\n"
        "  - It invents a file, command, endpoint, table, library, or version "
        "that the facts do not support.\n"
        "  - It gives install/run commands for the wrong ecosystem (e.g. npm "
        "for a Python-only project).\n"
        "  - It is empty, truncated, or does not address the section at all.\n\n"
        "Do NOT reject for style, length, tone, formatting, or for omitting "
        "something you merely think would be nice to include. Reasonable "
        "inference and summarization from the facts is expected and allowed — "
        "the draft does not need to quote the facts verbatim.\n\n"
        'Respond with ONLY a JSON object, no markdown fence, in this exact '
        'shape:\n'
        '{"verdict": "pass" | "fail", "notes": "<if fail, a specific numbered '
        'list of what is wrong and what it should say instead; empty string if '
        'pass>"}'
    )


def verifier_user_prompt(section_title: str, draft: str, context: str) -> str:
    return (
        f"Section under review: {section_title}\n\n"
        f"=== REAL facts extracted from the codebase ===\n{context}\n\n"
        f"=== DRAFTED section to fact-check ===\n{draft}\n\n"
        "Return your JSON verdict now."
    )
