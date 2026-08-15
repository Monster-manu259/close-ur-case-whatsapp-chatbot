# Repository Guidelines

## Project Structure & Module Organization
`main.py` is the FastAPI entry point and mounts routes from `src/api/`. Core application code lives under `src/`: `agents/` for workflow agents (with `agents/writers/` holding the section drafting agents), `graph/` for the LangGraph pipeline and its writer-task registry, `prompts/` for all prompt text, `utils/` for ingestion, scanning, and document assembly, `config/` for settings, and `models/` for shared state and the 14-section template. Tests and ad hoc verification scripts live in `tests/`. The `frontend/` folder currently contains a single manual upload page, `ingest_test.html`. Sample inputs and reference material live in `files/` and `evaluation/`.

## Build, Test, and Development Commands
Use Python 3.12 with the local virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

`python main.py` starts the API with reload on `http://127.0.0.1:8000`. You can also run `uvicorn main:app --reload` directly. For manual checks, open `frontend/ingest_test.html` in a browser and hit the `/ingest` endpoints.

Test scripts, all runnable as `python -m tests.<name>`:

- `pipeline_offline_test` — full graph end-to-end with the LLM stubbed. No API key or network needed; covers fan-out, the per-section retry loop, and assembly.
- `api_offline_test` — the same, driven through `POST /generate/zip` and `GET /status/{job_id}`.
- `git_clone` — repo-clone smoke test.
- `llm_test` — exercises real OpenAI connectivity (needs a live key and spends tokens).

Run the two offline suites before submitting changes; they are free and catch orchestration regressions.

## Coding Style & Naming Conventions
Follow existing Python style: 4-space indentation, `snake_case` for functions and variables, `PascalCase` for classes, and explicit type hints on request/response models. Keep modules focused by feature area (`src/api/v1/ingest.py`, `src/agents/ingestion_agent.py`). No formatter or linter is configured in this repo, so keep imports tidy and match surrounding style before submitting changes.

## Testing Guidelines
Current coverage is lightweight and mostly integration-oriented. Add new automated tests under `tests/` and name them `test_<feature>.py` if you introduce `pytest`; otherwise keep manual scripts narrowly scoped and executable with `python -m tests.<name>`. Validate API changes with the health check and at least one `/ingest` flow. Document any required env vars when a test depends on external services.

## Commit & Pull Request Guidelines
Recent commits use short, imperative summaries such as `updated requirements files` and `Refactor code structure for improved readability and maintainability`. Prefer concise subject lines that state the outcome, and keep them under roughly 72 characters when possible. Pull requests should include a short description, affected endpoints or modules, setup notes for reviewers, and screenshots or sample payloads when UI or API behavior changes.

## Security & Configuration Tips
Copy `.env.example` to `.env` and set `OPENAI_API_KEY` before running LLM-backed flows. Do not commit secrets, private repository tokens, or generated job data from `temp/jobs/`.
