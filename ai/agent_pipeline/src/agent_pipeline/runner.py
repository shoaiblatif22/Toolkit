"""Entry points that run the graph for one issue or for the next issue in the queue."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from .github import labels, queue
from .graph import PipelineState, Runtime, build_graph


def _checkpointer(path: str) -> SqliteSaver:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(path, check_same_thread=False))


def thread_config(rt: Runtime, number: int) -> dict[str, Any]:
    return {"configurable": {"thread_id": f"{rt.config.repo}#{number}"},
            "recursion_limit": 100}


def run_issue(rt: Runtime, number: int, *, resume: bool = False,
              checkpointer: Any = None) -> PipelineState:
    """Run the pipeline for one issue. With ``resume`` it continues from the last checkpoint."""
    cp = checkpointer or _checkpointer(rt.config.checkpoint_db)
    graph = build_graph(rt, checkpointer=cp)
    cfg = thread_config(rt, number)
    try:
        if resume and graph.get_state(cfg).next:
            return graph.invoke(None, cfg)
        return graph.invoke({"issue_number": number}, cfg)
    except Exception as e:
        rt.github.comment(number, f"The agent pipeline crashed: `{type(e).__name__}: {e}`.\n\n"
                                  "Relabel `agent:ready` to retry from scratch.")
        labels.set_state(rt.github, number, labels.BLOCKED)
        raise


def run_next(rt: Runtime, **kw: Any) -> PipelineState | None:
    """Claim and run the next ready story. Returns None when the queue is empty."""
    issue = queue.next_issue(rt.github, rt.config.story_labels)
    if issue is None:
        return None
    queue.claim(rt.github, issue["number"])
    return run_issue(rt, issue["number"], **kw)
