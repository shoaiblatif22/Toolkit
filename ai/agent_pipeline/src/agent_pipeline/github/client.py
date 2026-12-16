"""Thin GitHub REST client covering what the pipeline needs."""

from __future__ import annotations

import os
from typing import Any

import httpx

API = "https://api.github.com"


class GitHubClient:
    def __init__(self, repo: str, token: str | None = None, *, base_url: str = API,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.repo = repo
        token = token or os.environ.get("AGENT_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "agent-pipeline",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.token = token
        self._http = httpx.Client(base_url=base_url, headers=headers, timeout=30,
                                  transport=transport)

    # -- low level -------------------------------------------------------------------
    def _req(self, method: str, path: str, **kw: Any) -> Any:
        r = self._http.request(method, path, **kw)
        r.raise_for_status()
        return r.json() if r.content else None

    def _paged(self, path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = 1
        while True:
            batch = self._req("GET", path, params={**params, "per_page": 100, "page": page})
            out.extend(batch)
            if len(batch) < 100:
                return out
            page += 1

    # -- issues ----------------------------------------------------------------------
    def get_issue(self, number: int) -> dict[str, Any]:
        return self._req("GET", f"/repos/{self.repo}/issues/{number}")

    def list_issues(self, labels: list[str], state: str = "open") -> list[dict[str, Any]]:
        issues = self._paged(
            f"/repos/{self.repo}/issues",
            {"labels": ",".join(labels), "state": state, "sort": "created", "direction": "asc"},
        )
        return [i for i in issues if "pull_request" not in i]

    def search_issues(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        q = f"repo:{self.repo} is:issue {query}"
        return self._req("GET", "/search/issues", params={"q": q, "per_page": limit})["items"]

    def create_issue(self, title: str, body: str, labels: list[str]) -> dict[str, Any]:
        return self._req("POST", f"/repos/{self.repo}/issues",
                         json={"title": title, "body": body, "labels": labels})

    def comment(self, number: int, body: str) -> None:
        self._req("POST", f"/repos/{self.repo}/issues/{number}/comments", json={"body": body})

    def add_labels(self, number: int, labels: list[str]) -> None:
        self._req("POST", f"/repos/{self.repo}/issues/{number}/labels", json={"labels": labels})

    def remove_label(self, number: int, label: str) -> None:
        r = self._http.delete(f"/repos/{self.repo}/issues/{number}/labels/{label}")
        if r.status_code not in (200, 404):
            r.raise_for_status()

    def swap_label(self, number: int, old: list[str], new: str) -> None:
        for label in old:
            self.remove_label(number, label)
        self.add_labels(number, [new])

    def ensure_labels(self, labels: dict[str, str]) -> None:
        """Create any missing labels. ``labels`` maps name -> hex colour."""
        existing = {lbl["name"] for lbl in self._paged(f"/repos/{self.repo}/labels", {})}
        for name, color in labels.items():
            if name not in existing:
                self._req("POST", f"/repos/{self.repo}/labels", json={"name": name, "color": color})

    # -- pull requests ---------------------------------------------------------------
    def create_pull_request(self, head: str, base: str, title: str, body: str,
                            draft: bool = False) -> dict[str, Any]:
        return self._req("POST", f"/repos/{self.repo}/pulls",
                         json={"head": head, "base": base, "title": title, "body": body,
                               "draft": draft})

    def find_open_pull_request(self, head: str) -> dict[str, Any] | None:
        owner = self.repo.split("/")[0]
        prs = self._req("GET", f"/repos/{self.repo}/pulls",
                        params={"head": f"{owner}:{head}", "state": "open"})
        return prs[0] if prs else None
