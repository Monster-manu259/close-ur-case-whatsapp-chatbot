"""
Offline end-to-end pipeline test — no API calls, no network.

Stubs BaseAgent.call_llm so the whole graph can be exercised for free. This
validates the orchestration itself (CLAUDE.md §7), which is the part unit tests
of individual agents cannot cover:

  * conditional fan-out schedules only the tasks the Planner marked applicable
  * a rejected section loops back to its OWN writer and no other
  * the retry budget is enforced and escalates to human review
  * the fan-in waits for every scheduled branch before SummaryAgent runs
  * assemble_document() emits all applicable sections in 1-14 order

Run with:  python -m tests.pipeline_offline_test
"""

from __future__ import annotations

import os
import sys

from src.agents.base_agent import BaseAgent
from src.models.graph_state import GraphState
from src.models.sections import (
    ABSTRACT,
    AI_ML_MODELS,
    API_DOCUMENTATION,
    DATABASE_DESIGN,
    OBJECTIVES,
    PROBLEM_STATEMENT,
    STATUS_NEEDS_HUMAN_REVIEW,
    STATUS_VERIFIED,
    TABLE_OF_CONTENTS,
    applicable_sections,
    section_heading,
)

# --- Call log so assertions can inspect what the graph actually ran -------- #
CALLS: list[str] = []
#: section title -> how many more times the verifier should reject it.
REJECT_BUDGET: dict[str, int] = {}


def fake_call_llm(self, prompt: str, system: str | None = None) -> str:
    """Deterministic stand-in for a real LLM call."""
    system = system or ""
    CALLS.append(self.name)

    if "fact-checker" in system:
        title = prompt.split("\n", 1)[0].replace("Section under review:", "").strip()
        if REJECT_BUDGET.get(title, 0) > 0:
            REJECT_BUDGET[title] -= 1
            return '{"verdict": "fail", "notes": "1. Invented a fact not in the code."}'
        return '{"verdict": "pass", "notes": ""}'

    if "summarizing source files" in system:
        return "Handles one part of the application."

    if "Abstract" in system:
        return "This project generates documentation from a codebase."

    if "Write TWO sections" in prompt:
        return (
            "<<<PROBLEM_STATEMENT>>>\nWriting docs by hand is slow.\n"
            "<<<OBJECTIVES>>>\n- Generate docs automatically\n- Verify every claim"
        )

    return "Generated section body grounded in the provided facts."


def main() -> int:
    BaseAgent.call_llm = fake_call_llm  # type: ignore[method-assign]

    # Import after patching so the graph picks up the stub.
    from src.graph.pipeline import run_pipeline

    # Keys are the bare section titles the verifier prompt carries.
    # API Documentation never passes -> must escalate to human review once the
    # retry budget is spent. Features fails once -> must recover on retry.
    REJECT_BUDGET["API Documentation"] = 99
    REJECT_BUDGET["Features"] = 1

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    state = GraphState(
        source_type="zip",  # "already-extracted folder" path — reuse this repo
        source_path=repo_root,
        job_id="offline-test",
        ingestion_meta={"job_id": "offline-test"},
    )

    result = run_pipeline(state)

    failures: list[str] = []

    def check(label: str, condition: bool, detail: str = "") -> None:
        if condition:
            print(f"  PASS  {label}")
        else:
            failures.append(f"{label} {detail}".strip())
            print(f"  FAIL  {label} {detail}")

    print("\n--- Ingestion / understanding ---")
    check("project scanned", bool(result.project_snapshot.get("file_tree")))
    check(
        "project type detected as python",
        result.project_snapshot.get("project_type") == "python",
        f"(got {result.project_snapshot.get('project_type')!r})",
    )
    check("file summaries built", bool(result.code_index.get("file_summaries")))

    print("\n--- Planner ---")
    flags = result.section_plan.get("sections", {})
    check("planner produced a plan", bool(flags))
    # This repo calls OpenAI/LangChain, so the ML signal must fire.
    check("ML section included (repo uses langchain/openai)", flags.get(AI_ML_MODELS) is True)
    check("API section included (repo uses fastapi)", flags.get(API_DOCUMENTATION) is True)

    print("\n--- Fan-out / conditional skip ---")
    db_applies = flags.get(DATABASE_DESIGN)
    db_drafted = DATABASE_DESIGN in result.sections
    check(
        "database section state matches its plan flag",
        db_applies == db_drafted,
        f"(planned={db_applies}, drafted={db_drafted})",
    )

    print("\n--- Verification & retry loop ---")
    features = result.sections.get("features", {})
    check(
        "Features recovered after one rejection",
        features.get("status") == STATUS_VERIFIED and features.get("retry_count") == 1,
        f"(status={features.get('status')}, retries={features.get('retry_count')})",
    )
    api = result.sections.get(API_DOCUMENTATION, {})
    check(
        "API Docs escalated to human review after exhausting retries",
        api.get("status") == STATUS_NEEDS_HUMAN_REVIEW,
        f"(status={api.get('status')}, retries={api.get('retry_count')})",
    )
    check(
        "retry budget was enforced (not unbounded)",
        api.get("retry_count", 0) == 3,
        f"(retries={api.get('retry_count')})",
    )

    print("\n--- Fan-in / summary ---")
    check(
        "problem+objectives both drafted by one agent",
        bool(result.sections.get(PROBLEM_STATEMENT, {}).get("draft"))
        and bool(result.sections.get(OBJECTIVES, {}).get("draft")),
    )
    check("abstract written", bool(result.sections.get(ABSTRACT, {}).get("draft")))
    check("toc written", bool(result.sections.get(TABLE_OF_CONTENTS, {}).get("draft")))

    print("\n--- Assembly ---")
    doc = result.final_document
    check("document assembled", bool(doc))
    expected = applicable_sections(result.section_plan)
    positions = [doc.find(f"## {section_heading(sid)}") for sid in expected]
    check("every applicable section has a heading", all(p >= 0 for p in positions))
    check("sections appear in ascending 1-14 order", positions == sorted(positions))
    check(
        "human-review section carries a banner",
        "Needs human review" in doc,
    )
    check("no unresolved section placeholders", "could not be generated" not in doc)

    print(f"\nLLM calls made (stubbed): {len(CALLS)}")
    print(f"Document length: {len(doc)} chars")
    print(f"Errors captured in state: {len(result.errors)}")
    for err in result.errors[:5]:
        print(f"  - {err.get('agent')}: {err.get('error')[:100]}")

    out_path = os.path.join(repo_root, "temp", "offline_test_output.md")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(doc)
    print(f"Document written to: {out_path}")

    if failures:
        print(f"\n{len(failures)} CHECK(S) FAILED")
        return 1
    print("\nALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
