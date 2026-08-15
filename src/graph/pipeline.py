"""
LangGraph pipeline — agentic orchestration (CLAUDE.md §7).

Wires agents into a StateGraph so they pass GraphState between them instead of
being called ad hoc. Each node is a thin wrapper around an agent's run()
(CLAUDE.md §9).

Flow:
    START -> ingestion -> code_understanding -> planner
      -> (conditional fan-out, parallel) draft__<task>
           -> verify__<task>
                -> fail: back to draft__<task>   (per-section retry loop)
                -> pass: sections_complete       (fan-in)
      -> summary -> assemble -> END

Routing rules honored here:
  * DatabaseDesign / AiMl nodes are never scheduled unless the Planner flagged
    them, so no LLM call is wasted on a skipped section.
  * The retry loop is per task, not global — one failing section never forces
    unrelated sections to be re-drafted.
  * SummaryAgent runs only after the fan-in, so it can only read verified
    Problem Statement / Objectives / Features content.

Nodes return partial state updates rather than the whole state: parallel
branches writing the same key in one superstep would otherwise collide. The
`sections` / `errors` reducers on GraphState merge those partials.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from src.agents.code_understanding_agent import CodeUnderstandingAgent
from src.agents.ingestion_agent import IngestionAgent
from src.agents.planner_agent import PlannerAgent
from src.agents.summary_agent import SummaryAgent
from src.agents.verifier_agent import VerifierAgent
from src.config.settings import settings
from src.graph.writer_tasks import (
    WRITER_TASKS,
    draft_node_name,
    tasks_for_sections,
    verify_node_name,
)
from src.models.graph_state import GraphState
from src.models.sections import STATUS_NEEDS_REVISION
from src.utils.document_assembler import assemble_document

JOIN_NODE = "sections_complete"

# --- Reportable stages ----------------------------------------------------- #
# The graph has far more nodes than a caller wants to display (one draft/verify
# pair per writer task), so nodes are collapsed onto these six stages. Order is
# the order they are reached; progress is reported monotonically, so a retry
# bouncing a section back to its writer never rewinds the reported stage.
STAGE_ORDER: list[str] = [
    "ingestion",
    "code_understanding",
    "planning",
    "drafting",
    "verification",
    "assembly",
]


def stage_for_node(node_name: str) -> str | None:
    """Map a completed graph node onto one of STAGE_ORDER, or None if internal."""
    if node_name.startswith("draft__"):
        return "drafting"
    if node_name.startswith("verify__"):
        return "verification"
    return {
        "ingestion": "ingestion",
        "code_understanding": "code_understanding",
        "planner": "planning",
        JOIN_NODE: "verification",
        "summary": "assembly",
        "assemble": "assembly",
    }.get(node_name)


# --- Linear stage nodes: thin adapters from agent.run() to graph nodes ----- #


def ingestion_node(state: GraphState) -> GraphState:
    return IngestionAgent().run(state)


def code_understanding_node(state: GraphState) -> GraphState:
    return CodeUnderstandingAgent().run(state)


def planner_node(state: GraphState) -> GraphState:
    return PlannerAgent().run(state)


def summary_node(state: GraphState) -> dict:
    before = len(state.errors)
    result = SummaryAgent().run(state)
    return {"sections": result.sections, "errors": result.errors[before:]}


def assemble_node(state: GraphState) -> dict:
    """Deterministic formatting only — never an LLM call (CLAUDE.md §10)."""
    return {"final_document": assemble_document(state)}


def sections_complete_node(_state: GraphState) -> dict:
    """Fan-in barrier: every scheduled drafting branch lands here first."""
    return {}


def route_after_ingestion(state: GraphState) -> str:
    """
    Skip straight to assembly if ingestion produced nothing to analyze.

    IngestionAgent captures its own failures into state.errors and returns the
    state otherwise unchanged rather than raising (CLAUDE.md §9), so a bad
    clone/auth failure leaves project_snapshot empty. Without this check the
    graph would still run CodeUnderstandingAgent, the Planner, and all 12
    drafting/verify lanes against nothing — failing a second time with a
    confusing secondary error and burning a full retry budget per section for
    a run that was already dead. Route straight to assembly instead, which
    renders whatever's in state.errors as the visible failure reason.
    """
    if state.project_snapshot:
        return "code_understanding"
    return "assemble"


# --- Per-task drafting / verification nodes ------------------------------- #


def make_draft_node(task_id: str):
    """Node that runs one drafting agent and returns only its own sections."""
    task = WRITER_TASKS[task_id]

    def node(state: GraphState) -> dict:
        before = len(state.errors)
        result = task["factory"]().run(state)
        return {
            "sections": {
                sid: result.sections[sid]
                for sid in task["sections"]
                if sid in result.sections
            },
            "errors": result.errors[before:],
        }

    return node


def make_verify_node(task_id: str):
    """Node that fact-checks every section this task produced."""
    task = WRITER_TASKS[task_id]

    def node(state: GraphState) -> dict:
        before = len(state.errors)
        updated: dict = {}
        working = state
        for section_id in task["sections"]:
            working = VerifierAgent(section_id).run(working)
            if section_id in working.sections:
                updated[section_id] = working.sections[section_id]
        return {"sections": updated, "errors": working.errors[before:]}

    return node


def make_retry_router(task_id: str):
    """
    Route a verified task onward, or back to its own writer on rejection.

    Only STATUS_NEEDS_REVISION loops. Once the retry budget is spent the
    verifier marks the section for human review, which is terminal — so this
    can never spin forever.
    """
    task = WRITER_TASKS[task_id]
    retry_target = draft_node_name(task_id)

    def route(state: GraphState) -> str:
        for section_id in task["sections"]:
            record = state.sections.get(section_id) or {}
            if record.get("status") == STATUS_NEEDS_REVISION:
                return retry_target
        return JOIN_NODE

    return route


def plan_fanout(state: GraphState) -> list[str]:
    """
    Conditional fan-out: schedule only the tasks the Planner marked applicable.

    Returning a list runs those branches in parallel. Conditional sections the
    Planner skipped are simply never scheduled.
    """
    applicable = (state.section_plan or {}).get("parallel_group", [])
    targets = [draft_node_name(tid) for tid in tasks_for_sections(applicable)]
    # Nothing to draft (e.g. ingestion failed) -> go straight to the barrier.
    return targets or [JOIN_NODE]


# --- Graph construction --------------------------------------------------- #


def build_graph(checkpointer=None):
    """Construct and compile the pipeline graph."""
    graph = StateGraph(GraphState)

    graph.add_node("ingestion", ingestion_node)
    graph.add_node("code_understanding", code_understanding_node)
    graph.add_node("planner", planner_node)
    graph.add_node(JOIN_NODE, sections_complete_node)
    graph.add_node("summary", summary_node)
    graph.add_node("assemble", assemble_node)

    graph.add_edge(START, "ingestion")
    graph.add_conditional_edges(
        "ingestion",
        route_after_ingestion,
        {"code_understanding": "code_understanding", "assemble": "assemble"},
    )
    graph.add_edge("code_understanding", "planner")

    # One draft/verify pair per writer task, each with its own retry edge.
    for task_id in WRITER_TASKS:
        draft, verify = draft_node_name(task_id), verify_node_name(task_id)
        graph.add_node(draft, make_draft_node(task_id))
        graph.add_node(verify, make_verify_node(task_id))
        graph.add_edge(draft, verify)
        graph.add_conditional_edges(
            verify,
            make_retry_router(task_id),
            {draft: draft, JOIN_NODE: JOIN_NODE},
        )

    graph.add_conditional_edges(
        "planner",
        plan_fanout,
        {draft_node_name(tid): draft_node_name(tid) for tid in WRITER_TASKS}
        | {JOIN_NODE: JOIN_NODE},
    )

    graph.add_edge(JOIN_NODE, "summary")
    graph.add_edge("summary", "assemble")
    graph.add_edge("assemble", END)

    return graph.compile(checkpointer=checkpointer)


@lru_cache(maxsize=1)
def get_compiled_graph():
    """
    Compiled graph, built once and reused across requests.

    MemorySaver checkpoints after each stage so a large repo can resume instead
    of restarting (CLAUDE.md §7). Note it is in-process only — checkpoints do
    not survive a restart; swap in a persistent saver when that matters.
    """
    return build_graph(checkpointer=MemorySaver())


def run_pipeline(
    state: GraphState,
    on_progress: Callable[[str, dict], None] | None = None,
) -> GraphState:
    """
    Execute the pipeline synchronously and return the final GraphState.

    LangGraph returns the accumulated state as a dict; re-validate it back into
    a GraphState so callers get a typed object.

    `on_progress` is optional. Without it this invokes the graph as before.
    With it the graph is streamed instead, and the callback is invoked as each
    node finishes with (stage, snapshot) — `stage` being the STAGE_ORDER entry
    that node belongs to, and `snapshot` the accumulated state so far. That is
    what lets a queued run report where it actually is rather than just
    "working"; the graph itself is unchanged either way.

    Exceptions propagate to the caller in both modes.
    """
    config = {
        # Checkpoints are keyed per job so concurrent runs never share a thread.
        "configurable": {"thread_id": state.job_id or "default"},
        # Retry loops add supersteps; the default limit of 25 is too tight.
        "recursion_limit": settings.GRAPH_RECURSION_LIMIT,
    }
    graph = get_compiled_graph()

    if on_progress is None:
        result = graph.invoke(state, config=config)
        return _as_graph_state(result)

    latest: dict = {}
    pending_stage: str | None = None

    # "updates" names the node that just ran; "values" carries the accumulated
    # state. Both are needed: the node tells us the stage, the state tells us
    # what each section's status now is. LangGraph emits them as (mode, chunk).
    for mode, chunk in graph.stream(
        state, config=config, stream_mode=["updates", "values"]
    ):
        if mode == "updates":
            for node_name in chunk:
                stage = stage_for_node(node_name)
                if stage is not None:
                    pending_stage = stage
            continue

        latest = chunk
        if pending_stage is not None:
            # Report once the matching state snapshot has arrived, so the
            # callback never sees a stage ahead of the data behind it.
            on_progress(pending_stage, latest)
            pending_stage = None

    return _as_graph_state(latest)


def _as_graph_state(result) -> GraphState:
    """LangGraph hands back a dict; callers want the typed model."""
    if isinstance(result, GraphState):
        return result
    return GraphState.model_validate(result)
