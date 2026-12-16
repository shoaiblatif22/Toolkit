"""LangGraph pipeline: story issue -> code -> unit tests -> integration -> validation -> PR.

Agents do the thinking. Everything that must be trustworthy (fetching the issue, running
tests, git, opening the PR, labels) is plain code in graph nodes. Test results in state come
from real command runs, never from what an agent says.

The pipeline never merges. A PR is opened only when every gate passes, and merging to the
base branch is left to a human reviewer (enforce it with branch protection).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic_ai.models import Model
from pydantic_ai.usage import UsageLimits

from .agents.code_agents import coding_agent, integration_agent, validation_agent
from .config import PipelineConfig
from .github import labels
from .github.client import GitHubClient
from .llm import model_for
from .models import CodeChange, IntegrationResult, Story, TestReport, ValidationReport
from .story_format import story_as_prompt, story_from_issue
from .tools import AgentDeps
from .workspace import Workspace, WorkspaceError

log = logging.getLogger(__name__)
AGENT_USAGE = UsageLimits(request_limit=200)


class PipelineState(TypedDict, total=False):
    issue_number: int
    issue_url: str
    story: dict[str, Any]
    branch: str
    workdir: str
    changes: list[dict[str, Any]]
    unit_report: dict[str, Any]
    lint_report: dict[str, Any]
    integration_report: dict[str, Any]
    integration_result: dict[str, Any]
    validation: dict[str, Any]
    feedback: list[str]
    attempts: dict[str, int]
    status: Literal["running", "needs_info", "blocked", "pr_open"]
    reason: str
    pr_url: str


@dataclass
class Runtime:
    """Everything nodes need that does not belong in checkpointed state."""

    config: PipelineConfig
    github: GitHubClient
    models: dict[str, Model | str] = field(default_factory=dict)
    _workspace: Workspace | None = None

    def model(self, agent: str) -> Model | str:
        if agent not in self.models:
            self.models[agent] = model_for(self.config, agent)
        return self.models[agent]

    def workspace(self, state: PipelineState) -> Workspace:
        if self._workspace is None or str(self._workspace.root) != state["workdir"]:
            self._workspace = Workspace(Path(state["workdir"]))
        return self._workspace


def _slug(text: str, n: int = 40) -> str:
    out = "".join(c.lower() if c.isalnum() else "-" for c in text)
    return "-".join(p for p in out.split("-") if p)[:n].strip("-")


def _bump(state: PipelineState, key: str) -> dict[str, int]:
    attempts = dict(state.get("attempts") or {})
    attempts[key] = attempts.get(key, 0) + 1
    return attempts


def _report_text(name: str, report: dict[str, Any] | None) -> str:
    if not report:
        return f"{name}: not run"
    r = TestReport.model_validate(report)
    return f"{name}: {'PASSED' if r.passed else 'FAILED'} (`{r.command}`)\n```\n{r.output[-3000:]}\n```"


def build_graph(rt: Runtime, checkpointer: Any = None):
    cfg = rt.config
    limits = cfg.limits

    def deps(state: PipelineState) -> AgentDeps:
        return AgentDeps(workspace=rt.workspace(state), config=cfg)

    def story(state: PipelineState) -> Story:
        return Story.model_validate(state["story"])

    def save_progress(state: PipelineState) -> None:
        """Push the branch after each agent step so a retry on a new runner keeps the work."""
        try:
            rt.workspace(state).push(state["branch"])
        except WorkspaceError as e:  # best effort; open_pr pushes again and fails loudly
            log.warning("#%s: could not push progress: %s", state.get("issue_number"), e)

    # -- nodes -------------------------------------------------------------------------
    def fetch_issue(state: PipelineState) -> PipelineState:
        issue = rt.github.get_issue(state["issue_number"])
        try:
            s = story_from_issue(issue["title"], issue.get("body") or "")
        except ValueError as e:
            return {"status": "needs_info", "reason": str(e)}
        return {"story": s.model_dump(), "issue_url": issue.get("html_url", ""),
                "status": "running", "attempts": {}, "feedback": [], "changes": []}

    def setup_branch(state: PipelineState) -> PipelineState:
        branch = f"agent/issue-{state['issue_number']}-{_slug(state['story']['title'])}"
        ws = Workspace.prepare(cfg.repo, cfg.base_branch, branch, workdir=cfg.workdir,
                               token=rt.github.token)
        ws.sync_dependencies(cfg.commands.setup, cfg.commands.timeout_seconds, force=True)
        rt._workspace = ws
        return {"branch": branch, "workdir": str(ws.root)}

    def coding(state: PipelineState) -> PipelineState:
        prompt = "Implement this story.\n\n" + story_as_prompt(story(state))
        if state.get("feedback"):
            prompt += "\n\n## Feedback from the previous attempt (fix these first)\n"
            prompt += "\n".join(f"- {f}" for f in state["feedback"])
        out: CodeChange = coding_agent.run_sync(
            prompt, model=rt.model("coding"), deps=deps(state), usage_limits=AGENT_USAGE
        ).output
        n = len(state.get("changes") or []) + 1
        rt.workspace(state).commit_all(
            f"feat: {state['story']['title']} (#{state['issue_number']})\n\n"
            f"Coding agent, attempt {n}.\n\n{out.summary}"
        )
        save_progress(state)
        return {"changes": [*(state.get("changes") or []), out.model_dump()], "feedback": []}

    def run_unit_tests(state: PipelineState) -> PipelineState:
        ws = rt.workspace(state)
        setup = ws.sync_dependencies(cfg.commands.setup, cfg.commands.timeout_seconds)
        unit = (setup if setup and not setup.passed
                else ws.sh(cfg.commands.unit_tests, timeout=cfg.commands.timeout_seconds))
        # Keep the unit test result separate from lint so it reaches the validator as is.
        update: PipelineState = {"unit_report": unit.model_dump(), "lint_report": {}}
        failed = None if unit.passed else unit
        if unit.passed and cfg.commands.lint:
            lint = ws.sh(cfg.commands.lint, timeout=cfg.commands.timeout_seconds)
            update["lint_report"] = lint.model_dump()
            failed = None if lint.passed else lint
        update["feedback"] = []
        if failed:
            update["attempts"] = _bump(state, "unit")
            update["feedback"] = [f"`{failed.command}` failed:\n{failed.output[-4000:]}"]
        return update

    def integration(state: PipelineState) -> PipelineState:
        ws = rt.workspace(state)
        merge_output = ws.merge_base(cfg.base_branch)
        prompt = (
            "Integrate this story into the codebase.\n\n" + story_as_prompt(story(state))
            + f"\n\n## Merge of latest {cfg.base_branch}\n```\n{merge_output[-3000:]}\n```"
        )
        if state.get("feedback"):
            prompt += "\n\n## Problems from the previous integration run\n"
            prompt += "\n".join(f"- {f}" for f in state["feedback"])
        out: IntegrationResult = integration_agent.run_sync(
            prompt, model=rt.model("integration"), deps=deps(state), usage_limits=AGENT_USAGE
        ).output
        ws.commit_all(f"test: integrate #{state['issue_number']}\n\n{out.summary}")
        save_progress(state)
        update: PipelineState = {"integration_result": out.model_dump(), "feedback": []}
        if out.feedback_for_coding:
            update["feedback"] = out.feedback_for_coding
            update["attempts"] = _bump(state, "integration")
        return update

    def run_integration_tests(state: PipelineState) -> PipelineState:
        ws = rt.workspace(state)
        setup = ws.sync_dependencies(cfg.commands.setup, cfg.commands.timeout_seconds)
        reports = [setup] if setup and not setup.passed else [
            ws.sh(c, timeout=cfg.commands.timeout_seconds)
            for c in (cfg.commands.integration_tests, cfg.commands.unit_tests,
                      cfg.commands.lint) if c]
        failed = next((r for r in reports if not r.passed), None)
        report = failed or reports[0]
        update: PipelineState = {"integration_report": report.model_dump()}
        if failed:
            update["attempts"] = _bump(state, "integration")
            update["feedback"] = [f"`{failed.command}` failed:\n{failed.output[-4000:]}"]
        return update

    def validation(state: PipelineState) -> PipelineState:
        prompt = (
            "Validate this change against the story.\n\n" + story_as_prompt(story(state))
            + "\n\n## Test evidence (real command output)\n"
            + _report_text("Unit tests", state.get("unit_report")) + "\n\n"
            + _report_text("Integration tests", state.get("integration_report"))
            + ("\n\n" + _report_text("Lint", state["lint_report"])
               if state.get("lint_report") else "")
        )
        report: ValidationReport = validation_agent.run_sync(
            prompt, model=rt.model("validation"), deps=deps(state), usage_limits=AGENT_USAGE
        ).output
        update: PipelineState = {"validation": report.model_dump(), "feedback": []}
        # Pass rule is enforced here, not by the agent.
        n_criteria = len(story(state).acceptance_criteria)
        passed = (report.all_met() and len(report.criteria) >= n_criteria
                  and not report.requirement_gaps)
        if not passed:
            update["attempts"] = _bump(state, "validation")
            update["feedback"] = [
                f"Acceptance criterion {c.status}: {c.criterion}. {c.evidence}"
                for c in report.criteria if c.status != "met"
            ] + [f"Requirement gap: {g}" for g in report.requirement_gaps]
            if len(report.criteria) < n_criteria:
                update["feedback"].append("Not every acceptance criterion was assessed.")
        return update

    def open_pr(state: PipelineState) -> PipelineState:
        ws, n = rt.workspace(state), state["issue_number"]
        ws.push(state["branch"])
        pr = rt.github.find_open_pull_request(state["branch"]) or rt.github.create_pull_request(
            head=state["branch"], base=cfg.base_branch,
            title=f"{state['story']['title']} (#{n})", body=pr_body(state),
        )
        labels.set_state(rt.github, n, labels.PR_OPEN)
        rt.github.comment(n, f"All checks passed. Pull request ready for review: {pr['html_url']}\n\n"
                             "The agent will not merge it; a human must review and approve.")
        return {"status": "pr_open", "pr_url": pr["html_url"]}

    def escalate(state: PipelineState) -> PipelineState:
        n = state["issue_number"]
        if state.get("status") == "needs_info":
            rt.github.comment(n, f"The agent could not read this story: {state.get('reason')}. "
                                 "Please use the Story template sections.")
            labels.set_state(rt.github, n, labels.NEEDS_INFO)
            return {}
        if state.get("workdir") and state.get("branch"):
            try:
                rt.workspace(state).commit_all(f"wip: agent attempt for #{n}")
                rt.workspace(state).push(state["branch"])
            except Exception:  # best effort: the report below matters more
                log.exception("Could not push work in progress for #%s", n)
        rt.github.comment(n, blocked_report(state))
        labels.set_state(rt.github, n, labels.BLOCKED)
        return {"status": "blocked"}

    # -- routing -----------------------------------------------------------------------
    def after_fetch(state: PipelineState) -> str:
        return "escalate" if state.get("status") == "needs_info" else "setup_branch"

    def after_unit(state: PipelineState) -> str:
        if not state.get("feedback"):
            return "integration"
        return "coding" if state["attempts"].get("unit", 0) < limits.unit else "escalate"

    def after_integration_agent(state: PipelineState) -> str:
        if not state.get("feedback"):
            return "run_integration_tests"
        return "coding" if state["attempts"].get("integration", 0) < limits.integration else "escalate"

    def after_integration_tests(state: PipelineState) -> str:
        if state["integration_report"]["passed"]:
            return "validation"
        return "integration" if state["attempts"].get("integration", 0) < limits.integration else "escalate"

    def after_validation(state: PipelineState) -> str:
        if not state.get("feedback"):
            return "open_pr"
        return "coding" if state["attempts"].get("validation", 0) < limits.validation else "escalate"

    def logged(name: str, fn):
        """Log each stage so progress shows live in the CI log."""

        def run(state: PipelineState) -> PipelineState:
            n = state.get("issue_number")
            log.info("#%s %s: started (attempts %s)", n, name, state.get("attempts") or {})
            out = fn(state)
            for key in ("unit_report", "integration_report"):
                if out.get(key):
                    log.info("#%s %s: `%s` %s", n, name, out[key]["command"],
                             "passed" if out[key]["passed"] else "FAILED")
            if out.get("feedback"):
                log.info("#%s %s: %d problem(s) for the next attempt", n, name,
                         len(out["feedback"]))
            if out.get("status") and out["status"] != "running":
                log.info("#%s %s: status %s %s", n, name, out["status"], out.get("pr_url", ""))
            log.info("#%s %s: done", n, name)
            return out

        return run

    g = StateGraph(PipelineState)
    for name, fn in [("fetch_issue", fetch_issue), ("setup_branch", setup_branch),
                     ("coding", coding), ("run_unit_tests", run_unit_tests),
                     ("integration", integration), ("run_integration_tests", run_integration_tests),
                     ("validation", validation), ("open_pr", open_pr), ("escalate", escalate)]:
        g.add_node(name, logged(name, fn))
    g.add_edge(START, "fetch_issue")
    g.add_conditional_edges("fetch_issue", after_fetch, ["setup_branch", "escalate"])
    g.add_edge("setup_branch", "coding")
    g.add_edge("coding", "run_unit_tests")
    g.add_conditional_edges("run_unit_tests", after_unit, ["integration", "coding", "escalate"])
    g.add_conditional_edges("integration", after_integration_agent,
                            ["run_integration_tests", "coding", "escalate"])
    g.add_conditional_edges("run_integration_tests", after_integration_tests,
                            ["validation", "integration", "escalate"])
    g.add_conditional_edges("validation", after_validation, ["open_pr", "coding", "escalate"])
    g.add_edge("open_pr", END)
    g.add_edge("escalate", END)
    return g.compile(checkpointer=checkpointer)


def pr_body(state: PipelineState) -> str:
    n = state["issue_number"]
    lines = [f"Closes #{n}", "", "## Summary"]
    for c in state.get("changes") or []:
        lines.append(f"- {c['summary']}")
    v = state.get("validation")
    if v:
        lines += ["", "## Acceptance criteria", "", "| Criterion | Status | Evidence |",
                  "| --- | --- | --- |"]
        for c in v["criteria"]:
            lines.append(f"| {c['criterion']} | {c['status']} | {c['evidence']} |")
        lines += ["", v["summary"]]
        if v.get("observations"):
            lines += ["", "## Validator notes (non-blocking)", *[f"- {o}" for o in v["observations"]]]
    notes = (state.get("integration_result") or {}).get("observations")
    if notes:
        lines += ["", "## Integration notes (non-blocking)", *[f"- {o}" for o in notes]]
    lines += ["", "## Test evidence", "", _report_text("Unit tests", state.get("unit_report")), "",
              _report_text("Integration tests", state.get("integration_report")), "",
              "_Opened by the agent pipeline. It never merges: please review and approve._"]
    return "\n".join(lines)


def blocked_report(state: PipelineState) -> str:
    attempts = state.get("attempts") or {}
    lines = ["The agent pipeline stopped and needs a human.", "",
             f"Attempts: {', '.join(f'{k} {v}' for k, v in attempts.items()) or 'none'}"]
    if state.get("branch"):
        lines.append(f"Work in progress is on branch `{state['branch']}`.")
    if state.get("feedback"):
        lines += ["", "## Last problems", *[f"- {f[:1500]}" for f in state["feedback"]]]
    lines += ["", _report_text("Unit tests", state.get("unit_report")), "",
              _report_text("Integration tests", state.get("integration_report")), "",
              "Fix the story or the code, then relabel the issue `agent:ready` to retry."]
    return "\n".join(lines)
