"""
Prompts for CodeUnderstandingAgent.

Keep all prompt text here (not inline in the agent) so wording can be tuned in
one place and reused/versioned independently of agent logic.
"""

from __future__ import annotations


def file_summary_system() -> str:
    """System prompt: instruct the model to one-line summarize a source file."""
    return (
        "You are a senior engineer summarizing source files. "
        "Given one file's path and contents, reply with ONE short sentence "
        "describing what the file does. No preamble, no markdown, just the "
        "sentence. Example: 'Defines the SQLAlchemy models for users and orders.'"
    )


def file_summary_prompt(path: str, contents: str) -> str:
    """User prompt: the file path plus its (possibly truncated) contents."""
    return f"File path: {path}\n\nContents:\n{contents}"
