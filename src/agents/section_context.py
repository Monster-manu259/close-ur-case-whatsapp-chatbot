"""
Per-section context slicing.

Drafting agents never read raw code (CLAUDE.md §9) — they read the facts
CodeUnderstandingAgent already extracted into state.code_index, narrowed to
just the slice their section needs (workflow Step 9: "each writer only looks
at the small piece of project understanding that's relevant to it").

Every builder returns a plain text block that goes straight into a prompt.
"""

from __future__ import annotations

import os

from src.models.graph_state import GraphState
from src.models.sections import (
    API_DOCUMENTATION,
    ARCHITECTURE,
    AI_ML_MODELS,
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
from src.utils.scanner import CONFIG_FILES

# Filename fragments that hint a file carries configuration.
_CONFIG_HINTS = ("config", "settings", "env", ".ini", ".toml", ".yaml", ".yml")
# Filename fragments that hint a file defines routes/endpoints.
_API_HINTS = ("route", "api", "endpoint", "controller", "handler", "view", "urls")
# Filename fragments that hint a file defines persistence.
_DB_HINTS = ("model", "schema", "entity", "migration", "repository", "dao", "orm", ".sql")
# Filename fragments that hint a file does ML work.
_ML_HINTS = ("model", "train", "predict", "inference", "embed", "agent", "llm", "prompt")

# Keep prompts bounded — a huge repo must not blow the context window.
_MAX_SUMMARY_LINES = 60
_MAX_TREE_LINES = 120
_MAX_GRAPH_EDGES = 50


# --------------------------------------------------------------------------- #
# Generic helpers                                                             #
# --------------------------------------------------------------------------- #
def render_file_tree(node: dict, max_lines: int = _MAX_TREE_LINES) -> str:
    """Flatten the nested file_tree dict into an indented text listing."""
    if not node:
        return "(no file tree available)"

    lines: list[str] = []

    def walk(entry: dict, depth: int) -> None:
        if len(lines) >= max_lines:
            return
        name = entry.get("name", "?")
        if entry.get("type") == "dir":
            lines.append(f"{'  ' * depth}{name}/")
            for child in entry.get("children", []):
                walk(child, depth + 1)
        else:
            lines.append(f"{'  ' * depth}{name}")

    walk(node, 0)
    if len(lines) >= max_lines:
        lines.append("... (tree truncated)")
    return "\n".join(lines)


def _summary_lines(
    code_index: dict,
    predicate=None,
    limit: int = _MAX_SUMMARY_LINES,
) -> str:
    """Render `path: summary` lines, optionally filtered by a path predicate."""
    summaries: dict = code_index.get("file_summaries", {}) or {}
    picked = [
        f"- {path}: {summary}"
        for path, summary in summaries.items()
        if predicate is None or predicate(path)
    ]
    if not picked:
        return "(none found)"
    if len(picked) > limit:
        picked = picked[:limit] + [f"... ({len(picked) - limit} more omitted)"]
    return "\n".join(picked)


def _matches(path: str, hints: tuple[str, ...]) -> bool:
    lower = path.lower()
    return any(hint in lower for hint in hints)


def _is_dependency_file(path: str) -> bool:
    return os.path.basename(path) in CONFIG_FILES


def _signal_block(code_index: dict, key: str) -> str:
    """Render the detected/evidence block for one signal (database/ml/api)."""
    signal = (code_index.get("detected_frameworks", {}) or {}).get(key, {}) or {}
    detected = bool(signal.get("detected"))
    evidence = signal.get("evidence") or []
    lines = [f"Detected: {detected}"]
    if evidence:
        lines.append("Evidence (file: matched marker):")
        lines.extend(f"  - {item}" for item in evidence)
    return "\n".join(lines)


def _project_basics(state: GraphState) -> str:
    """The small header block nearly every section wants."""
    snap = state.project_snapshot or {}
    languages = snap.get("languages", {}) or {}
    entry_points = snap.get("entry_points") or []
    stats = snap.get("size_stats", {}) or {}
    sub_projects = snap.get("sub_projects") or []

    lines = [
        f"Project type: {snap.get('project_type') or 'unknown'}",
        f"Primary language: {languages.get('primary') or 'unknown'}",
        f"Language breakdown: {languages.get('by_language') or {}}",
        f"Entry points: {entry_points or 'none detected'}",
        f"Size: {stats.get('total_files', 0)} files, {stats.get('total_dirs', 0)} dirs",
    ]
    if sub_projects:
        listed = ", ".join(
            f"{p.get('path') or '.'} ({p.get('type')})" for p in sub_projects
        )
        lines.append(f"Sub-projects: {listed}")
    return "\n".join(lines)


def _all_signals(code_index: dict) -> str:
    return (
        f"Database signal -> {_signal_block(code_index, 'database')}\n\n"
        f"API signal -> {_signal_block(code_index, 'api')}\n\n"
        f"AI/ML signal -> {_signal_block(code_index, 'ml')}"
    )


# --------------------------------------------------------------------------- #
# Per-section builders                                                        #
# --------------------------------------------------------------------------- #
def _broad_context(state: GraphState) -> str:
    """Shared slice for the inferential sections (overview/problem/features)."""
    ci = state.code_index or {}
    return (
        f"{_project_basics(state)}\n\n"
        f"=== Signals ===\n{_all_signals(ci)}\n\n"
        f"=== What each file does ===\n{_summary_lines(ci)}"
    )


def _architecture_context(state: GraphState) -> str:
    ci = state.code_index or {}
    graph: dict = ci.get("dependency_graph", {}) or {}
    edges = [
        f"- {src} -> {', '.join(targets)}" for src, targets in list(graph.items())
    ]
    if len(edges) > _MAX_GRAPH_EDGES:
        edges = edges[:_MAX_GRAPH_EDGES] + [
            f"... ({len(graph) - _MAX_GRAPH_EDGES} more omitted)"
        ]
    edge_text = "\n".join(edges) if edges else "(no intra-project imports detected)"
    return (
        f"{_project_basics(state)}\n\n"
        f"=== How files connect (import graph) ===\n{edge_text}\n\n"
        f"=== Signals ===\n{_all_signals(ci)}\n\n"
        f"=== What each file does ===\n{_summary_lines(ci)}"
    )


def _tech_stack_context(state: GraphState) -> str:
    ci = state.code_index or {}
    return (
        f"{_project_basics(state)}\n\n"
        f"=== Dependency / manifest files ===\n"
        f"{_summary_lines(ci, _is_dependency_file)}\n\n"
        f"=== Signals ===\n{_all_signals(ci)}"
    )


def _folder_structure_context(state: GraphState) -> str:
    snap = state.project_snapshot or {}
    return (
        f"{_project_basics(state)}\n\n"
        f"=== File tree ===\n{render_file_tree(snap.get('file_tree', {}))}"
    )


def _installation_context(state: GraphState) -> str:
    ci = state.code_index or {}
    return (
        f"{_project_basics(state)}\n\n"
        f"=== Dependency / manifest files present ===\n"
        f"{_summary_lines(ci, _is_dependency_file)}\n\n"
        f"=== Config-ish files present ===\n"
        f"{_summary_lines(ci, lambda p: _matches(p, _CONFIG_HINTS), limit=25)}"
    )


def _configuration_context(state: GraphState) -> str:
    ci = state.code_index or {}
    return (
        f"{_project_basics(state)}\n\n"
        f"=== Configuration-related files ===\n"
        f"{_summary_lines(ci, lambda p: _matches(p, _CONFIG_HINTS) or _is_dependency_file(p))}"
    )


def _api_context(state: GraphState) -> str:
    ci = state.code_index or {}
    return (
        f"{_project_basics(state)}\n\n"
        f"=== API signal ===\n{_signal_block(ci, 'api')}\n\n"
        f"=== Route / controller / handler files ===\n"
        f"{_summary_lines(ci, lambda p: _matches(p, _API_HINTS))}"
    )


def _database_context(state: GraphState) -> str:
    ci = state.code_index or {}
    return (
        f"{_project_basics(state)}\n\n"
        f"=== Database signal ===\n{_signal_block(ci, 'database')}\n\n"
        f"=== Model / schema / migration files ===\n"
        f"{_summary_lines(ci, lambda p: _matches(p, _DB_HINTS))}"
    )


def _ml_context(state: GraphState) -> str:
    ci = state.code_index or {}
    return (
        f"{_project_basics(state)}\n\n"
        f"=== AI/ML signal ===\n{_signal_block(ci, 'ml')}\n\n"
        f"=== Model / training / inference files ===\n"
        f"{_summary_lines(ci, lambda p: _matches(p, _ML_HINTS))}"
    )


_BUILDERS = {
    OVERVIEW: _broad_context,
    PROBLEM_STATEMENT: _broad_context,
    OBJECTIVES: _broad_context,
    FEATURES: _broad_context,
    ARCHITECTURE: _architecture_context,
    TECH_STACK: _tech_stack_context,
    FOLDER_STRUCTURE: _folder_structure_context,
    INSTALLATION_GUIDE: _installation_context,
    CONFIGURATION: _configuration_context,
    API_DOCUMENTATION: _api_context,
    DATABASE_DESIGN: _database_context,
    AI_ML_MODELS: _ml_context,
}


def build_context(section_id: str, state: GraphState) -> str:
    """Return the prompt-ready fact slice for one section."""
    builder = _BUILDERS.get(section_id, _broad_context)
    return builder(state)
