"""Command line: agent-pipeline <command>."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import load_config


def _runtime(args):
    from .github.client import GitHubClient
    from .graph import Runtime

    cfg = load_config(args.config)
    return Runtime(config=cfg, github=GitHubClient(cfg.repo))


def cmd_next(args) -> int:
    from .runner import run_next

    state = run_next(_runtime(args))
    if state is None:
        print("Nothing to build. See the reason above.")
        return 0
    print(json.dumps({k: state.get(k) for k in ("issue_number", "status", "pr_url")}))
    return 0 if state.get("status") == "pr_open" else 1


def cmd_run(args) -> int:
    from .github import queue
    from .runner import run_issue

    rt = _runtime(args)
    queue.claim(rt.github, args.issue)
    state = run_issue(rt, args.issue, resume=not args.fresh)
    print(json.dumps({k: state.get(k) for k in ("issue_number", "status", "pr_url")}))
    return 0 if state.get("status") == "pr_open" else 1


def cmd_check(args) -> int:
    from .agents.ticket import triage_issue

    rt = _runtime(args)
    result = triage_issue(rt.github, args.issue, rt.model("ticket"))
    print(result.model_dump_json(indent=2))
    return 0


def cmd_ticket(args) -> int:
    from .agents.ticket import create_story_issue, refine_story

    rt = _runtime(args)
    refined, _ = refine_story(args.idea, rt.model("ticket"), github=rt.github)
    print(refined.model_dump_json(indent=2))
    if args.create:
        issue = create_story_issue(rt.github, refined.story, ready=not refined.questions)
        print(f"Created {issue['html_url']}")
    return 0


def cmd_cancelled(args) -> int:
    """Called when a build run is cancelled: free the queue, keep the checkpoint."""
    from .github import labels

    github = _runtime(args).github
    for issue in github.list_issues([labels.IN_PROGRESS]):
        github.comment(issue["number"], "The pipeline run was cancelled. Its progress is saved: "
                                        "relabel `agent:ready` to pick up where it stopped.")
        labels.set_state(github, issue["number"], labels.BLOCKED)
    return 0


def cmd_labels(args) -> int:
    from .github import labels

    _runtime(args).github.ensure_labels(labels.COLOURS)
    print("Labels ready.")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="agent-pipeline")
    p.add_argument("--config", default="pipeline.yaml", help="path to pipeline.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("next", help="claim and build the next ready story").set_defaults(fn=cmd_next)

    r = sub.add_parser("run", help="build one story issue")
    r.add_argument("issue", type=int)
    r.add_argument("--fresh", action="store_true",
                   help="ignore the last checkpoint and start from scratch")
    r.set_defaults(fn=cmd_run)

    c = sub.add_parser("check", help="ticket agent: check a human-written story issue")
    c.add_argument("issue", type=int)
    c.set_defaults(fn=cmd_check)

    t = sub.add_parser("ticket", help="ticket agent: refine an idea into a story")
    t.add_argument("idea")
    t.add_argument("--create", action="store_true", help="file it on GitHub")
    t.set_defaults(fn=cmd_ticket)

    sub.add_parser("cancelled", help="mark in-progress stories blocked after a cancelled run"
                   ).set_defaults(fn=cmd_cancelled)
    sub.add_parser("labels", help="create the pipeline labels in the repo").set_defaults(fn=cmd_labels)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
                        stream=sys.stdout, force=True)
    for noisy in ("httpx", "httpcore", "openai", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
