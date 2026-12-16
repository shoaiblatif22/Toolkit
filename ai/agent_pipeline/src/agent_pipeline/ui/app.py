"""Streamlit ticket UI.

Enter a rough story, let the ticket agent refine it, review and edit the result, then file it
on GitHub as ``agent:ready``. Run with ``agent-pipeline ui`` or
``streamlit run src/agent_pipeline/ui/app.py -- --config pipeline.yaml``.
"""

from __future__ import annotations

import argparse
import os
import sys

import streamlit as st

from agent_pipeline.agents.ticket import create_story_issue, refine_story
from agent_pipeline.config import load_config
from agent_pipeline.github import labels
from agent_pipeline.github.client import GitHubClient
from agent_pipeline.github.queue import ordered_ready_issues
from agent_pipeline.llm import model_for
from agent_pipeline.models import RefinedStory, Story
from agent_pipeline.story_format import issue_title, render_issue_body

FIELDS = [
    ("title", "Title", "Short and imperative, e.g. Export invoices as CSV", False),
    ("user_story", "Story", "As a <user>, I want <goal>, so that <benefit>.", True),
    ("requirements", "Requirements", "One per line", True),
    ("user_flow", "User Interaction / Design / User Flow", "Steps the user takes", True),
    ("acceptance_criteria", "Acceptance Criteria", "One per line: Given ..., when ..., then ...", True),
    ("testing", "Testing", "Unit tests, integration tests, manual checks", True),
    ("depends_on", "Depends on", "Issue numbers, e.g. 12, 15", False),
    ("out_of_scope", "Out of scope", "Optional", True),
]
LIST_FIELDS = {"requirements", "acceptance_criteria"}


def _args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--config", default=os.environ.get("PIPELINE_CONFIG", "pipeline.yaml"))
    return p.parse_known_args(sys.argv[1:])[0]


@st.cache_resource
def _setup(config_path: str):
    cfg = load_config(config_path)
    return cfg, GitHubClient(cfg.repo), model_for(cfg, "ticket")


def _story_to_fields(story: Story) -> dict[str, str]:
    d = story.model_dump()
    for k in LIST_FIELDS:
        d[k] = "\n".join(d[k])
    d["depends_on"] = ", ".join(str(n) for n in story.depends_on)
    d["out_of_scope"] = d.get("out_of_scope") or ""
    return d


def _fields_to_story(values: dict[str, str]) -> Story:
    data = dict(values)
    for k in LIST_FIELDS:
        data[k] = [ln.strip(" -*") for ln in values[k].splitlines() if ln.strip(" -*")]
    data["depends_on"] = [int(x) for x in values["depends_on"].replace("#", "").replace(",", " ").split()
                          if x.isdigit()]
    data["out_of_scope"] = values["out_of_scope"] or None
    return Story.model_validate(data)


def _field_inputs(prefix: str, defaults: dict[str, str]) -> dict[str, str]:
    out = {}
    for key, label, help_text, multiline in FIELDS:
        widget = st.text_area if multiline else st.text_input
        out[key] = widget(label, value=defaults.get(key, ""), help=help_text, key=f"{prefix}{key}")
    return out


def new_ticket_page(cfg, github, model) -> None:
    ss = st.session_state
    ss.setdefault("refined", None)
    ss.setdefault("history", None)
    ss.setdefault("round", 0)

    st.subheader("1. Your draft")
    with st.form("draft"):
        draft = _field_inputs("draft_", {})
        go = st.form_submit_button("Refine with the ticket agent", type="primary")
    if go:
        if not draft["title"] or not draft["user_story"]:
            st.error("A title and a story line are needed.")
        else:
            with st.spinner("Refining..."):
                refined, history = refine_story(draft, model, github=github)
            ss.refined, ss.history, ss.round = refined, history, ss.round + 1

    refined: RefinedStory | None = ss.refined
    if refined is None:
        return

    st.divider()
    st.subheader("2. Refined story")
    if refined.duplicates:
        st.warning("Possible duplicates: " + "; ".join(
            f"#{d.number} {d.title} ({d.reason})" for d in refined.duplicates))
    if refined.assumptions:
        st.info("Assumptions made:\n" + "\n".join(f"- {a}" for a in refined.assumptions))

    answers = []
    if refined.questions:
        st.markdown("**Clarifying questions**")
        for i, q in enumerate(refined.questions):
            a = st.text_input(q, key=f"q{ss.round}_{i}")
            if a:
                answers.append(f"Q: {q}\nA: {a}")

    edited = _field_inputs(f"r{ss.round}_", _story_to_fields(refined.story))
    notes = st.text_area("Anything else for the agent?", key=f"notes{ss.round}")

    col1, col2 = st.columns(2)
    if col1.button("Refine again"):
        feedback = "\n\n".join(
            [*answers, "Author's edited version:\n" + render_issue_body(_fields_to_story(edited)),
             notes]).strip()
        with st.spinner("Refining..."):
            refined, history = refine_story({}, model, github=github, history=ss.history,
                                            feedback=feedback)
        ss.refined, ss.history, ss.round = refined, history, ss.round + 1
        st.rerun()

    story = _fields_to_story(edited)
    st.divider()
    st.subheader("3. Preview")
    st.markdown(f"**{issue_title(story)}**  \nLabels: `{labels.STORY}`, `{labels.READY}`")
    st.markdown(render_issue_body(story))
    if col2.button("Create issue on GitHub", type="primary"):
        issue = create_story_issue(github, story, ready=True)
        st.success(f"Created [#{issue['number']}]({issue['html_url']}). It is in the queue.")
        ss.refined, ss.history = None, None


def queue_page(cfg, github) -> None:
    st.subheader("Pickup order")
    ready = ordered_ready_issues(github)
    if ready:
        for pos, i in enumerate(ready, 1):
            st.markdown(f"{pos}. [#{i['number']} {i['title']}]({i['html_url']})")
    else:
        st.caption("No stories are ready.")
    for state in (labels.IN_PROGRESS, labels.PR_OPEN, labels.NEEDS_INFO, labels.BLOCKED,
                  labels.TRIAGE):
        issues = github.list_issues([labels.STORY, state])
        with st.expander(f"{state} ({len(issues)})", expanded=state == labels.IN_PROGRESS):
            for i in issues:
                st.markdown(f"- [#{i['number']} {i['title']}]({i['html_url']})")
    if st.button("Refresh"):
        st.rerun()


def main() -> None:
    st.set_page_config(page_title="Story tickets", layout="wide")
    cfg, github, model = _setup(_args().config)
    st.title("Story tickets")
    st.caption(f"Repo: {cfg.repo} · ticket model: {cfg.models.ticket}")
    tab_new, tab_queue = st.tabs(["New ticket", "Queue"])
    with tab_new:
        new_ticket_page(cfg, github, model)
    with tab_queue:
        queue_page(cfg, github)


main()
