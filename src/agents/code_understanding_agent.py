"""
CodeUnderstandingAgent — the first real LLM agent (CLAUDE.md §6.2).

Reads state.project_snapshot (built by ingestion) and produces state.code_index.
Combines three things that operate on the same input:

  1. File summarization (Step 4, LLM) — go file-by-file, "what does this file do?"
  2. Dependency mapping  (Step 5, mechanical) — import lines -> connection graph
  3. Signal detection    (Step 6, mechanical) — DB / ML / API flags

Only THIS agent reads raw code off disk; downstream drafting agents read the
code_index it produces (CLAUDE.md §9).
"""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor

from src.agents.base_agent import BaseAgent
from src.config.settings import settings
from src.models.graph_state import GraphState
from src.prompts.code_understanding import file_summary_prompt, file_summary_system
from src.utils.scanner import (
    NOISE_DIRS,
    select_important_files,
    read_file_safely,
)


# Import markers (in code) grouped by signal. Mechanical, deterministic.
_DB_MARKERS = [
    "sqlalchemy", "django.db", "psycopg2", "pymongo", "mongoengine",
    "sqlite3", "mysql", "peewee", "tortoise", "prisma", "sequelize",
    "mongoose", "typeorm", "gorm", "hibernate", "flask_sqlalchemy",
]
_ML_MARKERS = [
    "tensorflow", "torch", "pytorch", "keras", "sklearn", "scikit-learn",
    "xgboost", "lightgbm", "transformers", "huggingface", "onnx", "spacy",
    "numpy.*model", "openai", "langchain", "llama",
]
_API_MARKERS = [
    "fastapi", "flask", "django.urls", "express", "koa", "@nestjs",
    "spring", "gin-gonic", "aiohttp", "starlette", "@app.route",
    "@router.", "app.get(", "app.post(", "router.get(", "router.post(",
]

# Dependency-file names -> raw text scanned for the same markers.
_DEP_FILES = {
    "requirements.txt", "pyproject.toml", "Pipfile", "setup.py",
    "package.json", "pom.xml", "build.gradle", "go.mod", "Cargo.toml",
    "Gemfile", "composer.json",
}

# Regexes to pull imported module/paths per language (best-effort).
_IMPORT_PATTERNS = [
    re.compile(r"^\s*import\s+([\w.]+)", re.M),                    # python: import x
    re.compile(r"^\s*from\s+([\w.]+)\s+import\s+(.+)", re.M),      # python: from x import a, b
    re.compile(r"""(?:import|require)\s*\(?\s*['"]([^'"]+)['"]""", re.M),  # js/ts
    re.compile(r"""^\s*import\s+.*?from\s+['"]([^'"]+)['"]""", re.M),      # js/ts es-module
]


class CodeUnderstandingAgent(BaseAgent):
    """Builds code_index from the ingested project."""

    def __init__(self):
        # Per-file summaries are simple/high-volume -> cheapest tier.
        super().__init__(model_tier="small")

    # ------------------------------------------------------------------ #
    def run(self, state: GraphState) -> GraphState:
        snapshot = state.project_snapshot or {}
        root = snapshot.get("root_path") or state.source_path
        if not root or not os.path.isdir(root):
            return self.handle_error(
                state, ValueError("No valid project root to analyze.")
            )

        files = select_important_files(root, snapshot)

        # 1. Summaries (LLM, concurrent). 2. read text once, reuse for imports.
        file_texts: dict[str, str] = {}
        for rel in files:
            file_texts[rel] = read_file_safely(
                os.path.join(root, rel), settings.MAX_FILE_CHARS
            )

        file_summaries = self._summarize_files(state, file_texts)

        # 3. Dependency graph (mechanical).
        dependency_graph = self._build_dependency_graph(files, file_texts)

        # 4. Signals (mechanical): scan code text + dependency files.
        detected_frameworks = self._detect_signals(root, file_texts)

        state.code_index = {
            "file_summaries": file_summaries,
            "dependency_graph": dependency_graph,
            "detected_frameworks": detected_frameworks,
            "analyzed_file_count": len(file_summaries),
        }
        return state

    # ------------------------------------------------------------------ #
    def _summarize_files(
        self, state: GraphState, file_texts: dict[str, str]
    ) -> dict[str, str]:
        """One LLM call per file, run concurrently. Failures are captured."""

        def summarize(rel: str) -> tuple[str, str]:
            text = file_texts.get(rel, "")
            if not text.strip():
                return rel, "(empty or unreadable file)"
            prompt = file_summary_prompt(rel, text)
            try:
                return rel, self.call_llm(prompt, system=file_summary_system())
            except Exception as exc:  # noqa: BLE001 - keep going on per-file failure
                self.handle_error(state, exc)
                return rel, "(summary unavailable)"

        summaries: dict[str, str] = {}
        if not file_texts:
            return summaries

        workers = max(1, settings.SUMMARY_CONCURRENCY)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for rel, summary in pool.map(summarize, list(file_texts.keys())):
                summaries[rel] = summary
        return summaries

    # ------------------------------------------------------------------ #
    def _build_dependency_graph(
        self, files: list[str], file_texts: dict[str, str]
    ) -> dict[str, list[str]]:
        """
        Map each file to other project files it appears to import.

        Mechanical + best-effort: extract import targets, then match them to
        known repo files by basename/module name. Only intra-project edges are
        kept (external libs are ignored here).
        """
        # Index repo files by basename (no ext) and by module-ish path.
        by_stem: dict[str, list[str]] = {}
        for rel in files:
            stem = os.path.splitext(os.path.basename(rel))[0]
            by_stem.setdefault(stem, []).append(rel)

        graph: dict[str, list[str]] = {}
        for rel in files:
            text = file_texts.get(rel, "")
            if not text:
                continue
            targets: set[str] = set()
            for pattern in _IMPORT_PATTERNS:
                for match in pattern.findall(text):
                    # A match may be a string or a tuple (multi-group pattern).
                    groups = match if isinstance(match, tuple) else (match,)
                    for group in groups:
                        # Each group may list several names ("a, b as c").
                        for token in re.split(r"[,\s]+", group.strip()):
                            token = token.split(" as ")[0].strip()
                            if not token:
                                continue
                            # Candidate stems from any path/module segment.
                            for seg in re.split(r"[./\\]", token):
                                for cand in by_stem.get(seg, []):
                                    if cand != rel:
                                        targets.add(cand)
            if targets:
                graph[rel] = sorted(targets)
        return graph

    # ------------------------------------------------------------------ #
    def _detect_signals(
        self, root: str, file_texts: dict[str, str]
    ) -> dict[str, dict]:
        """Scan code + dependency files for DB / ML / API markers."""
        # Start from already-read code text, then add any dependency files
        # that weren't in the summarizable set.
        blobs: list[tuple[str, str]] = list(file_texts.items())

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in NOISE_DIRS]
            for fname in filenames:
                if fname in _DEP_FILES:
                    rel = os.path.relpath(
                        os.path.join(dirpath, fname), root
                    ).replace(os.sep, "/")
                    if rel not in file_texts:
                        blobs.append(
                            (rel, read_file_safely(
                                os.path.join(dirpath, fname), settings.MAX_FILE_CHARS
                            ))
                        )

        def scan(markers: list[str]) -> list[str]:
            evidence: list[str] = []
            for rel, text in blobs:
                low = text.lower()
                for m in markers:
                    if m in low:
                        evidence.append(f"{rel}: '{m}'")
                        break
            return evidence[:10]  # cap evidence list

        db = scan(_DB_MARKERS)
        ml = scan(_ML_MARKERS)
        api = scan(_API_MARKERS)

        return {
            "database": {"detected": bool(db), "evidence": db},
            "ml": {"detected": bool(ml), "evidence": ml},
            "api": {"detected": bool(api), "evidence": api},
        }
