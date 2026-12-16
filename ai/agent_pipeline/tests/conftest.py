from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")


class FakeGitHub:
    """In-memory stand-in for GitHubClient."""

    def __init__(self, repo: str = "acme/app") -> None:
        self.repo = repo
        self.token = None
        self.issues: dict[int, dict[str, Any]] = {}
        self.comments: list[tuple[int, str]] = []
        self.prs: list[dict[str, Any]] = []

    def add_issue(self, number: int, title: str, body: str, labels: list[str],
                  state: str = "open") -> dict[str, Any]:
        issue = {"number": number, "title": title, "body": body, "state": state,
                 "labels": [{"name": n} for n in labels],
                 "html_url": f"https://github.com/{self.repo}/issues/{number}"}
        self.issues[number] = issue
        return issue

    def label_names(self, number: int) -> set[str]:
        return {lbl["name"] for lbl in self.issues[number]["labels"]}

    # GitHubClient API
    def get_issue(self, number: int) -> dict[str, Any]:
        return self.issues[number]

    def list_issues(self, labels: list[str], state: str = "open") -> list[dict[str, Any]]:
        return sorted((i for i in self.issues.values()
                       if i["state"] == state and set(labels) <= self.label_names(i["number"])),
                      key=lambda i: i["number"])

    def search_issues(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        return [i for i in self.issues.values() if query.lower() in i["title"].lower()][:limit]

    def create_issue(self, title: str, body: str, labels: list[str]) -> dict[str, Any]:
        return self.add_issue(max(self.issues, default=0) + 1, title, body, labels)

    def comment(self, number: int, body: str) -> None:
        self.comments.append((number, body))

    def add_labels(self, number: int, labels: list[str]) -> None:
        for name in labels:
            if name not in self.label_names(number):
                self.issues[number]["labels"].append({"name": name})

    def remove_label(self, number: int, label: str) -> None:
        self.issues[number]["labels"] = [lbl for lbl in self.issues[number]["labels"]
                                         if lbl["name"] != label]

    def swap_label(self, number: int, old: list[str], new: str) -> None:
        for label in old:
            self.remove_label(number, label)
        self.add_labels(number, [new])

    def create_pull_request(self, head, base, title, body, draft=False):
        pr = {"number": 100 + len(self.prs), "head": head, "base": base, "title": title,
              "body": body, "html_url": f"https://github.com/{self.repo}/pull/{100 + len(self.prs)}"}
        self.prs.append(pr)
        return pr

    def find_open_pull_request(self, head):
        return next((p for p in self.prs if p["head"] == head), None)


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """A clone of a local bare 'origin' with one commit on main."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    work = tmp_path / "work"
    _git(tmp_path, "clone", str(origin), str(work))
    _git(work, "config", "user.name", "t")
    _git(work, "config", "user.email", "t@example.com")
    _git(work, "checkout", "-b", "main")
    (work / "README.md").write_text("# app\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "init")
    _git(work, "push", "-u", "origin", "main")
    return work
