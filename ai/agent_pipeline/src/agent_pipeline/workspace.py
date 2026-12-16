"""A git checkout of the target repo that agents can read, write and test in."""

from __future__ import annotations

import fnmatch
import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .models import TestReport

OUTPUT_TAIL = 8000
IGNORED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".agent-work",
                ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build"}


# Files whose change means dependencies must be installed again.
DEPENDENCY_FILES = ("pyproject.toml", "setup.py", "setup.cfg", "requirements*.txt", "uv.lock",
                    "poetry.lock", "Pipfile", "Pipfile.lock", "package.json", "package-lock.json",
                    "yarn.lock", "pnpm-lock.yaml", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock",
                    "Gemfile", "Gemfile.lock")


class WorkspaceError(RuntimeError):
    pass


@dataclass
class Workspace:
    root: Path

    # -- paths -------------------------------------------------------------------------
    def resolve(self, rel: str) -> Path:
        """Resolve a repo-relative path, refusing anything outside the checkout or in .git."""
        p = (self.root / rel).resolve()
        root = self.root.resolve()
        if p != root and root not in p.parents:
            raise WorkspaceError(f"Path escapes the repository: {rel}")
        if ".git" in p.relative_to(root).parts:
            raise WorkspaceError("The .git directory is off limits")
        return p

    def iter_files(self, pattern: str = "*"):
        root = self.root.resolve()
        for p in sorted(root.rglob("*")):
            rel = p.relative_to(root)
            if any(part in IGNORED_DIRS for part in rel.parts) or not p.is_file():
                continue
            if fnmatch.fnmatch(str(rel), pattern) or fnmatch.fnmatch(p.name, pattern):
                yield rel

    # -- commands ----------------------------------------------------------------------
    def sh(self, cmd: str, timeout: int = 900) -> TestReport:
        try:
            proc = subprocess.run(cmd, shell=True, check=False, cwd=self.root, capture_output=True,
                                  text=True, timeout=timeout)
            out, code = proc.stdout + proc.stderr, proc.returncode
        except subprocess.TimeoutExpired as e:
            out = f"{e.stdout or ''}{e.stderr or ''}\nTimed out after {timeout}s"
            code = 124
        return TestReport(command=cmd, passed=code == 0, exit_code=code, output=out[-OUTPUT_TAIL:])

    def git(self, *args: str) -> str:
        proc = subprocess.run(["git", *args], check=False, cwd=self.root, capture_output=True, text=True)
        if proc.returncode != 0:
            raise WorkspaceError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
        return proc.stdout

    def dependency_fingerprint(self) -> str:
        digest = hashlib.sha256()
        for rel in self.iter_files():
            if any(fnmatch.fnmatch(rel.name, pat) for pat in DEPENDENCY_FILES):
                digest.update(str(rel).encode())
                digest.update((self.root / rel).read_bytes())
        return digest.hexdigest()

    def sync_dependencies(self, setup_cmd: str | None, timeout: int = 900,
                          force: bool = False) -> TestReport | None:
        """Run the setup command if dependency files changed since it last ran.

        Agents add packages while they work, so tests must not run against the
        environment installed before coding started. Returns the setup report when it
        ran, otherwise None.
        """
        if not setup_cmd:
            return None
        marker = self.root / ".git" / "agent-pipeline-deps"
        current = self.dependency_fingerprint()
        if not force and marker.exists() and marker.read_text() == current:
            return None
        report = self.sh(setup_cmd, timeout=timeout)
        if report.passed:
            marker.write_text(current)
        return report

    # -- git workflow ------------------------------------------------------------------
    @classmethod
    def prepare(cls, repo: str, base_branch: str, branch: str, *, workdir: str | None,
                token: str | None, base_dir: str = ".agent-work") -> Workspace:
        """Get a clean checkout on ``branch`` created from the latest ``base_branch``."""
        if workdir:
            ws = cls(Path(workdir))
        else:
            target = Path(base_dir) / repo.replace("/", "__")
            if not (target / ".git").exists():
                auth = f"x-access-token:{token}@" if token else ""
                target.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["git", "clone", f"https://{auth}github.com/{repo}.git", str(target)],
                               check=True, capture_output=True)
            ws = cls(target)
        ws.git("fetch", "origin", base_branch)
        ws.git("checkout", "-B", branch, f"origin/{base_branch}")
        ws.ensure_identity()
        ws.exclude(".agent-work/")
        return ws

    def ensure_identity(self) -> None:
        for key, value in (("user.name", "agent-pipeline[bot]"),
                           ("user.email", "agent-pipeline@users.noreply.github.com")):
            try:
                self.git("config", key)
            except WorkspaceError:
                self.git("config", key, value)

    def exclude(self, pattern: str) -> None:
        """Keep pipeline files (checkpoints, clones) out of commits."""
        exclude = self.root / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        current = exclude.read_text() if exclude.exists() else ""
        if pattern not in current.splitlines():
            exclude.write_text(current + ("" if current.endswith("\n") or not current else "\n")
                               + pattern + "\n")

    def commit_all(self, message: str) -> bool:
        self.git("add", "-A")
        if not self.git("status", "--porcelain").strip():
            return False
        self.git("commit", "-m", message)
        return True

    def merge_base(self, base_branch: str) -> str:
        """Merge the latest base branch. Returns git's output; conflicts are left in the tree."""
        self.git("fetch", "origin", base_branch)
        proc = subprocess.run(["git", "merge", "--no-edit", f"origin/{base_branch}"],
                              check=False, cwd=self.root, capture_output=True, text=True)
        return proc.stdout + proc.stderr

    def diff(self, base_branch: str) -> str:
        try:
            return self.git("diff", f"origin/{base_branch}...HEAD")
        except WorkspaceError:
            return self.git("diff", "HEAD")

    def push(self, branch: str) -> None:
        self.git("push", "--force-with-lease", "-u", "origin", branch)

    def restore(self, branch: str, base_branch: str) -> None:
        """Check out ``branch`` as last pushed, e.g. on a fresh runner after a failure.

        Falls back to the local branch, then to a new branch from the base, so resuming
        never fails just because nothing was pushed yet.
        """
        self.ensure_identity()
        self.exclude(".agent-work/")
        if self.git("branch", "--show-current").strip() == branch:
            return
        try:
            self.git("fetch", "origin", branch)
            self.git("checkout", "-B", branch, "FETCH_HEAD")
            return
        except WorkspaceError:
            pass
        try:
            self.git("checkout", branch)
        except WorkspaceError:
            self.git("fetch", "origin", base_branch)
            self.git("checkout", "-B", branch, f"origin/{base_branch}")
