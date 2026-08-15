# AI Code Documentation

An agentic AI documentation generator. Give it a project — a **Git repo URL** or a **Zip upload** — and it analyzes the codebase and produces a structured, 14-section project documentation file (Markdown + PDF) without a developer writing it by hand.

The system is a **multi-agent pipeline orchestrated with [LangGraph](https://github.com/langchain-ai/langgraph)** ([src/graph/pipeline.py](src/graph/pipeline.py)), not a single-shot prompt. Each agent has one narrow responsibility, and all agents read and write a single shared `GraphState` object ([src/models/graph_state.py](src/models/graph_state.py)).

## Why Agentic, Not a Linear Script

- Which sections apply (e.g. Database Design, AI/ML Models) depends on what's actually detected in the codebase — a decision step (`PlannerAgent`), not a fixed sequence.
- Repos don't fit in one context window — context is retrieved per-section from `code_index`, not dumped in all at once.
- Output is verified and self-corrected — drafted sections are checked against real code facts by `VerifierAgent`; failures loop back to the same writer, not a global restart.
- Some sections have hard dependencies — `SummaryAgent` (Abstract/TOC) cannot run until Problem Statement, Objectives, and Features are verified.
- Different sections need different reasoning strategies — one generalist prompt produces shallow output.

This deliberately avoids collapsing into a single "read repo, write whole doc" prompt, and never skips the Verifier — hallucinated install commands, fake API routes, and invented DB tables are the main failure mode this architecture exists to prevent.

## The 14-Section Document

Sections 13–14 are conditional — only included when a database or ML framework is actually detected in the codebase.

1. Abstract
2. Table of Contents
3. Project Overview
4. Problem Statement
5. Objectives
6. Features
7. System Architecture
8. Technology Stack
9. Folder Structure
10. Installation Guide
11. Configuration
12. API Documentation
13. Database Design *(conditional)*
14. AI/ML Models *(conditional)*

## Architecture

```
START → ingestion → code_understanding → planner
  → (conditional fan-out, parallel) draft__<task> → verify__<task>
        fail (needs_revision) → back to draft__<task>   [own writer only]
        pass/escalated        → sections_complete (fan-in barrier)
  → summary → assemble → END
```

- **IngestionAgent** — mechanical, no LLM. Clones/extracts the source, filters noise, builds the file tree, detects project type and entry points.
- **CodeUnderstandingAgent** — first LLM agent. Produces per-file summaries, a dependency graph, and DB/ML/API signal detection.
- **PlannerAgent** — decides which of the 14 sections apply and how drafting fans out.
- **Writer agents** (`SimpleSectionWriterAgent`, `OverviewAgent`, `ProblemObjectivesAgent`, `FeaturesAgent`, `ArchitectureAgent`, `ApiDocsAgent`, `DatabaseDesignAgent`, `AiMlAgent`) — draft individual sections from `code_index`, never from raw code.
- **VerifierAgent** — checks each draft against `code_index` facts; failures route back to the originating writer, capped by a retry budget.
- **SummaryAgent** — writes the Abstract and Table of Contents last, from already-verified content only.
- **assemble_document()** — plain function that orders the final sections and flags anything left unresolved after retries.

LLM access goes through a provider registry ([src/config/llm_providers.py](src/config/llm_providers.py)) supporting **OpenAI**, **Groq**, and **Gemini**, selected via `LLM_PROVIDER`.

See [CLAUDE.md](CLAUDE.md) for the full architectural rationale and agent roster.

## Requirements

- Python 3.12
- An API key for at least one supported LLM provider (OpenAI, Groq, or Gemini)

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

`uv` is used for dependency locking (`uv.lock` is checked in), but plain `pip install -r requirements.txt` works too.

Copy `.env.example` to `.env` and set the API key for your chosen provider (defaults to `OPENAI_API_KEY`) before running anything LLM-backed.

## Running

```powershell
python main.py
# or: uvicorn main:app --reload
```

The API is served at `http://127.0.0.1:8000`. For a manual walkthrough, open [frontend/ingest_test.html](frontend/ingest_test.html) in a browser (or visit `http://127.0.0.1:8000/ingest_test.html` once the server is running) to exercise the ingestion endpoints.

## API

| Endpoint | Description |
|---|---|
| `POST /ingest/git-repo` | Runs ingestion → code understanding → planning synchronously for a Git repo; returns `project_snapshot`, `code_index`, `section_plan` without drafting sections. |
| `POST /ingest/file-upload` | Same as above, for an uploaded zip. |
| `POST /generate/git` | Queues the full 14-section pipeline for a Git repo. Returns a `job_id` immediately. |
| `POST /generate/zip` | Queues the full 14-section pipeline for an uploaded zip. |
| `GET /status/{job_id}` | Poll a queued run; includes the finished document once complete. |
| `GET /download/{job_id}` | Download the finished document as PDF or Markdown (`?format=pdf\|md`). |
| `GET /health` | Health check. |

A full `/generate` run makes dozens of LLM calls and executes in a background task — poll `/status/{job_id}` until it reports `completed`. The `/ingest` endpoints are useful for quickly inspecting a repo without paying for full section drafting.

## Testing

No pytest — test scripts run as modules:

```powershell
python -m tests.pipeline_offline_test   # full graph, LLM stubbed — no key/network needed
python -m tests.api_offline_test        # same, driven through POST /generate/zip + GET /status/{job_id}
python -m tests.git_clone               # repo-clone smoke test
python -m tests.llm_test                # real OpenAI call — needs a live key, spends tokens
```

Run the two offline suites before submitting changes — they're free and catch orchestration regressions (fan-out correctness, per-section retry isolation, retry-budget escalation, fan-in barrier, assembly order).

## Project Layout

```
main.py                 FastAPI entry point, mounts src/api/routes.py
src/agents/             Workflow agents (agents/writers/ holds section drafting agents)
src/graph/              LangGraph pipeline and writer-task registry
src/prompts/            All prompt text
src/utils/              Ingestion, scanning, and document assembly
src/config/             Settings and LLM provider registry
src/models/             Shared state (GraphState) and the 14-section template
frontend/               Single manual test page (ingest_test.html) — not a real frontend
tests/                  Offline/online test scripts (run as python -m tests.<name>)
files/, evaluation/     Sample inputs and reference material
temp/jobs/{job_id}/     Scratch space — cloned/extracted source, gitignored
results/{job_id}/       Finished deliverables, gitignored
```

## Configuration

All configuration lives in [src/config/settings.py](src/config/settings.py) and `.env` — see [.env.example](.env.example) for the full list of options, including provider selection, model tier overrides, LangSmith tracing, upload size limits, and retry limits.

## Security Notes

Do not commit secrets, private repo access tokens, or anything under `temp/` or `results/` — both are gitignored by default.
