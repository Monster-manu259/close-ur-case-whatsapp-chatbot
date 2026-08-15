# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Is

An agentic AI documentation generator. A developer provides a project as a **Git repo URL** or a **Zip upload**; the system analyzes the codebase and generates a structured 14-section project documentation file (Markdown + PDF) without the developer writing it by hand.

The system is a **multi-agent pipeline orchestrated with LangGraph** ([src/graph/pipeline.py](src/graph/pipeline.py)), not a single-shot prompt. Each agent has one narrow responsibility and all agents read/write one shared `GraphState` object ([src/models/graph_state.py](src/models/graph_state.py)).

## Why Agentic, Not a Linear Script

- Which sections apply (e.g. Database Design, AI/ML Models) depends on what's actually detected in the codebase — a decision step (`PlannerAgent`), not a fixed sequence.
- Repos don't fit in one context window — context is retrieved per-section from `code_index`, not dumped in all at once.
- Output is verified and self-corrected — drafted sections are checked against real code facts by `VerifierAgent`; failures loop back to the same writer, not a global restart.
- Some sections have hard dependencies — `SummaryAgent` (Abstract/TOC) cannot run until Problem Statement, Objectives, and Features are verified.
- Different sections need different reasoning strategies — one generalist prompt produces shallow output.

Do not collapse this into a single "read repo, write whole doc" prompt, and do not skip the Verifier "to save time" — hallucinated install commands, fake API routes, and invented DB tables are the main failure mode this architecture exists to prevent.

## Commands

Python 3.12, local venv (`uv` is used for locking — `uv.lock` is checked in — but `pip` works too).

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python main.py               # http://127.0.0.1:8000 with reload
# or: uvicorn main:app --reload
```

Copy `.env.example` to `.env` and set `OPENAI_API_KEY` before running anything LLM-backed.

Test scripts (no pytest — run as modules):

```powershell
python -m tests.pipeline_offline_test   # full graph, LLM stubbed — no key/network needed
python -m tests.api_offline_test        # same, driven through POST /generate/zip + GET /status/{job_id}
python -m tests.git_clone               # repo-clone smoke test
python -m tests.llm_test                # real OpenAI call — needs a live key, spends tokens
```

Run the two offline suites before submitting changes; they're free and catch orchestration regressions (fan-out correctness, per-section retry isolation, retry-budget escalation, fan-in barrier, assembly order). For manual checks, open `frontend/ingest_test.html` in a browser and hit the `/ingest` endpoints, or use `/generate/git`, `/generate/zip`, `/status/{job_id}`.

No linter/formatter is configured — match surrounding style (4-space indent, `snake_case` functions/vars, `PascalCase` classes, explicit type hints on request/response models).

## Shared State (`GraphState`)

Everything flows through one Pydantic object in [src/models/graph_state.py](src/models/graph_state.py) — never invent a parallel state object.

```python
class GraphState(BaseModel):
    source_type: str            # "git" | "zip"
    source_path: str            # git URL or extracted path
    job_id: str                 # names temp/jobs/{job_id}/
    ingestion_meta: dict        # transient (job_id, access_token) — kept out of project_snapshot so secrets never reach output

    project_snapshot: dict      # IngestionAgent: file_tree, languages, project_type, entry_points, size_stats
    code_index: dict            # CodeUnderstandingAgent: file_summaries, dependency_graph, detected_frameworks (db/ml/api flags)
    section_plan: dict          # PlannerAgent: which of the 14 sections apply + parallel_group

    sections: dict              # { section_id: { draft, status, verification_notes, retry_count } }
    final_document: str         # assemble_document() output
    errors: list                # cross-agent error/log capture
```

`sections` and `errors` are `Annotated` with LangGraph reducers (`merge_sections`, `operator.add`) because writer/verifier nodes fan out in parallel — nodes must return **partial** state updates (only the keys they touch), never the whole state, or parallel branches writing the same key in one superstep raise `InvalidUpdateError`.

## The 14-Section Document (fixed — never reorder/renumber)

Single source of truth: [src/models/sections.py](src/models/sections.py) (`SECTION_ORDER`). Sections 13–14 are conditional on `code_index.detected_frameworks`.

```
1. Abstract                 (SummaryAgent, generated LAST)
2. Table of Contents        (SummaryAgent, generated LAST)
3. Project Overview         (OverviewAgent)
4. Problem Statement    ┐   (ProblemObjectivesAgent — one agent, two sections)
5. Objectives            ┘
6. Features                 (FeaturesAgent)
7. System Architecture      (ArchitectureAgent)
8. Technology Stack     ┐
9. Folder Structure      │  (SimpleSectionWriterAgent — ONE reusable class, 4 params)
10. Installation Guide   │
11. Configuration        ┘
12. API Documentation       (ApiDocsAgent)
13. Database Design         (DatabaseDesignAgent — conditional: only if a DB is detected)
14. AI/ML Models             (AiMlAgent — conditional: only if ML libs/models are detected)
```

## Agent Roster

Rule of thumb: **plain function** for mechanical/deterministic work (cloning, extracting, scanning, assembling — no LLM call); **agent class extending `BaseAgent`** ([src/agents/base_agent.py](src/agents/base_agent.py)) only where the AI reasons, decides, summarizes, or generates text; **one reusable agent class** (not one class per section) when multiple sections share a drafting/checking pattern.

- `BaseAgent` — abstract base. `run(state)` (abstract), `call_llm(prompt, system)` (real LLM call with exponential-backoff retry via `settings.MAX_RETRIES`), `handle_error(state, error)` (append to `state.errors`). Construct with `uses_llm=False` for mechanical agents — `call_llm()` raises if called. `model_tier` (`small`/`medium`/`large`) picks the model from `settings.MODEL_SMALL/MEDIUM/LARGE`. The chat client itself comes from [src/config/llm_providers.py](src/config/llm_providers.py)'s `PROVIDERS` registry, keyed by `settings.LLM_PROVIDER` (`openai` | `groq` | `gemini`) — `BaseAgent` never hardcodes a vendor. Every provider wraps a LangChain `BaseChatModel` (`.invoke()` → `AIMessage`), so `call_llm()` is identical regardless of which one is active. To add a provider (e.g. Anthropic), add one `ProviderSpec` entry there plus its API-key env var in `settings.py` — nothing else changes.
- [IngestionAgent](src/agents/ingestion_agent.py) — mechanical, no LLM. Clones/extracts, filters noise, builds the file tree, detects project type/entry points → `project_snapshot`.
- [CodeUnderstandingAgent](src/agents/code_understanding_agent.py) — first LLM agent. Per-file summaries (concurrency capped by `settings.SUMMARY_CONCURRENCY`, files truncated at `settings.MAX_FILE_CHARS`), dependency graph, DB/ML/API signal detection → `code_index`.
- [PlannerAgent](src/agents/planner_agent.py) — decides which sections apply and the parallel drafting group from `code_index` signals → `section_plan`.
- [SimpleSectionWriterAgent](src/agents/writers/simple_section_writer.py) — reusable, instantiated once per section id for Tech Stack / Folder Structure / Installation Guide / Configuration. Do not create separate classes for these.
- Dedicated writer classes (kept separate — merging hurts output quality): `OverviewAgent`, `ProblemObjectivesAgent` (sections 4+5 together), `FeaturesAgent`, `ArchitectureAgent`, `ApiDocsAgent`, `DatabaseDesignAgent`, `AiMlAgent` — all in [src/agents/writers/](src/agents/writers/).
- [VerifierAgent](src/agents/verifier_agent.py) — reusable, instantiated per section id. Checks a draft against `code_index` facts. Pass → `STATUS_VERIFIED`. Fail → `STATUS_NEEDS_REVISION`, routed back to the originating writer; after `settings.MAX_SECTION_RETRIES` it becomes `STATUS_NEEDS_HUMAN_REVIEW` (terminal — guarantees the retry loop can't spin forever).
- [SummaryAgent](src/agents/summary_agent.py) — runs last among content agents. Writes Abstract + TOC, reading only already-**verified** Problem Statement / Objectives / Features (`SUMMARY_DEPENDENCIES` in `sections.py`) — never draft/unverified content.
- [assemble_document()](src/utils/document_assembler.py) — plain function, not an agent, zero LLM calls. Orders sections 1–14 (skipping inapplicable ones), inserts a visible review banner for any section that hit `STATUS_NEEDS_HUMAN_REVIEW` rather than silently shipping or dropping it. `write_document` / `write_pdf` in the same module render to `results/{job_id}/`.

Drafting agents must only read from `state.code_index` — never raw code directly. `code_index` (built once by `CodeUnderstandingAgent`) is the single source of truth for all writers.

## Orchestration ([src/graph/pipeline.py](src/graph/pipeline.py), [src/graph/writer_tasks.py](src/graph/writer_tasks.py))

```
START → ingestion → code_understanding → planner
  → (conditional fan-out, parallel) draft__<task> → verify__<task>
        fail (needs_revision) → back to draft__<task>   [own writer only]
        pass/escalated        → sections_complete (fan-in barrier)
  → summary → assemble → END
```

The graph doesn't hand-wire one branch per section — it's generated from `WRITER_TASKS` in `writer_tasks.py`, a registry mapping `task_id → {sections: [...], factory: () -> BaseAgent}`. A *task* is one drafting-agent invocation; usually one section, but `problem_objectives` covers two sections drafted/retried together as a unit. `plan_fanout()` schedules `draft__<task>` only for tasks whose sections `PlannerAgent` marked applicable — `DatabaseDesignAgent`/`AiMlAgent` are never scheduled (and never billed) when not flagged. To add a new drafting agent/section: add its section id to `sections.py`, add one entry to `WRITER_TASKS`, and the graph wires the draft/verify/retry nodes automatically — don't hand-edit `pipeline.py`'s node/edge list.

The compiled graph ([get_compiled_graph()](src/graph/pipeline.py)) is built once (`lru_cache`) with a `MemorySaver` checkpointer keyed by `job_id`, so a run can in principle resume after a stage instead of restarting from scratch — but it's in-process only and checkpoints don't survive a process restart (same tradeoff as the in-memory job store below). `settings.GRAPH_RECURSION_LIMIT` (100) is raised above LangGraph's default 25 because per-section retry loops add supersteps.

## API Layer

- `src/api/v1/ingest.py` (`/ingest/git-repo`, `/ingest/file-upload`) — runs ingestion → code understanding → planning **synchronously** and returns `project_snapshot`/`code_index`/`section_plan` directly. Useful for quick inspection without paying for full section drafting.
- `src/api/v1/generate.py` (`/generate/git`, `/generate/zip`, `/status/{job_id}`, `/download/{job_id}`) — the full 14-section flow. A full run makes dozens of LLM calls, so these queue the pipeline via `BackgroundTasks` and return a `job_id` immediately; poll `/status/{job_id}`. Job bookkeeping is the in-memory store in [src/core/job_store.py](src/core/job_store.py) — non-durable, lost on restart, not safe across multiple workers.
- PDF rendering failure must never fail the job — the Markdown is the primary deliverable; a PDF error is recorded into `state.errors` and the run still completes (see `_run_job` in `generate.py`).
- Exceptions: raise the typed exceptions in [src/core/exceptions.py](src/core/exceptions.py) (e.g. `PrivateRepoAuthException`, `InvalidGitUrlException`, `RepoCloneException`, `InvalidZipFileException`) rather than generic `HTTPException` — ingestion errors from `state.errors` are translated back into these by `_raise_first_error`.

## Coding Conventions

- Every agent extends `BaseAgent` — no standalone agent classes.
- Every LangGraph node is a thin wrapper calling an agent's `run()`, e.g. `def code_understanding_node(state): return CodeUnderstandingAgent().run(state)`. Fan-out/fan-in nodes (`make_draft_node`, `make_verify_node`) additionally slice the returned `sections`/`errors` down to just what that task owns, since parallel branches must return partial updates.
- Config (API key, model tiers, retry limits, temp storage paths) lives in [src/config/settings.py](src/config/settings.py) / `.env` — never hardcode in agent files.
- Prompt text lives under [src/prompts/](src/prompts/), not inline in agent code.
- Don't add a new agent class for a section unless its reasoning/context needs genuinely differ from the existing reusable agents (`SimpleSectionWriterAgent`, `VerifierAgent`) — check the Agent Roster above first.

## Repo Layout Notes

`main.py` is the FastAPI entry point, mounts `src/api/routes.py`. `frontend/ingest_test.html` is a single manual upload page for the `/ingest` endpoints — not a real frontend. `files/` and `evaluation/` hold sample inputs/reference material. `temp/jobs/{job_id}/` is scratch space (cloned/extracted source + intermediate state, gitignored); `results/{job_id}/` holds finished deliverables (also gitignored) — kept separate so clearing scratch never deletes output. Do not commit secrets, private repo tokens, or anything under `temp/`/`results/`.
