"""Entry points that run the graph for one issue or for the next issue in the queue."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from .github import labels, queue
from .graph import PipelineState, Runtime, build_graph
from .story_format import story_from_issue
from .workspace import Workspace

log = logging.getLogger(__name__)


def _checkpointer(path: str) -> SqliteSaver:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(path, check_same_thread=False))


def thread_config(rt: Runtime, number: int) -> dict[str, Any]:
    return {"configurable": {"thread_id": f"{rt.config.repo}#{number}"},
            "recursion_limit": 100}


def run_issue(rt: Runtime, number: int, *, resume: bool = True,
              checkpointer: Any = None) -> PipelineState:
    """Run the pipeline for one issue, picking up from its last checkpoint when it has one.

    - A run that crashed or was cancelled continues with the stage that was running.
    - A blocked run continues from the stage that failed, with its retry counters reset
      and the story re-read from the issue, so a fix to the story is picked up.
    - Anything else (no checkpoint, needs_info, PR already opened) starts from scratch.
    Pass ``resume=False`` to always start from scratch.
    """
    cp = checkpointer or _checkpointer(rt.config.checkpoint_db)
    graph = build_graph(rt, checkpointer=cp)
    cfg = thread_config(rt, number)
    try:
        if resume and _prepare_resume(rt, graph, cfg, number):
            return graph.invoke(None, cfg)
        return graph.invoke({"issue_number": number}, cfg)
    except Exception as e:
        rt.github.comment(number, f"The agent pipeline crashed: `{type(e).__name__}: {e}`.\n\n"
                                  "Relabel `agent:ready` to retry; it picks up where it stopped.")
        labels.set_state(rt.github, number, labels.BLOCKED)
        raise


def _prepare_resume(rt: Runtime, graph: Any, cfg: dict[str, Any], number: int) -> bool:
    """Get the graph and workspace ready to continue. Returns False to start from scratch."""
    snapshot = graph.get_state(cfg)
    values = snapshot.values or {}
    if not values.get("branch"):
        return False
    if any(node not in graph.nodes for node in snapshot.next):
        log.info("#%s: checkpoint is from an older pipeline layout, starting fresh", number)
        return False
    if snapshot.next:  # interrupted mid-run
        log.info("#%s: resuming at %s", number, ", ".join(snapshot.next))
    elif values.get("status") == "blocked":
        history = list(graph.get_state_history(cfg))  # newest first
        i = next((k for k, h in enumerate(history) if h.next == ("escalate",)), None)
        if i is None or i + 1 >= len(history) or not history[i + 1].next:
            return False
        failed_node = history[i + 1].next[0]
        if failed_node not in graph.nodes:
            return False
        update: dict[str, Any] = {"attempts": {}, "status": "running"}
        issue = rt.github.get_issue(number)
        try:
            update["story"] = story_from_issue(issue["title"], issue.get("body") or "").model_dump()
        except ValueError:
            pass  # keep the story from the checkpoint
        graph.update_state(history[i].config, update, as_node=failed_node)
        log.info("#%s: resuming after %s failed, retry counters reset", number, failed_node)
    else:
        return False
    if not Path(values["workdir"]).exists():  # fresh machine without a configured workdir
        Workspace.prepare(rt.config.repo, rt.config.base_branch, values["branch"],
                          workdir=rt.config.workdir, token=rt.github.token)
    ws = rt.workspace(values)
    ws.restore(values["branch"], rt.config.base_branch)
    ws.sync_dependencies(rt.config.commands.setup, rt.config.commands.timeout_seconds, force=True)
    return True


def run_next(rt: Runtime, **kw: Any) -> PipelineState | None:
    """Claim and run the next ready story. Returns None when the queue is empty."""
    issue = queue.next_issue(rt.github, rt.config.story_labels)
    if issue is None:
        return None
    queue.claim(rt.github, issue["number"])
    return run_issue(rt, issue["number"], **kw)
