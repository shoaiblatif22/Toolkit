"""Tools shared by the code-facing agents. All file access is confined to the workspace."""

from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic_ai import ModelRetry, RunContext

from .config import PipelineConfig
from .workspace import Workspace, WorkspaceError

MAX_READ_LINES = 600
MAX_SEARCH_HITS = 100


@dataclass
class AgentDeps:
    workspace: Workspace
    config: PipelineConfig


def _resolve(ctx: RunContext[AgentDeps], path: str):
    try:
        return ctx.deps.workspace.resolve(path)
    except WorkspaceError as e:
        raise ModelRetry(str(e)) from e


# -- read-only ---------------------------------------------------------------------------
def list_files(ctx: RunContext[AgentDeps], pattern: str = "*") -> str:
    """List repository files matching a glob pattern such as `src/*.py` or `*.md`."""
    files = [str(p) for p in ctx.deps.workspace.iter_files(pattern)]
    return "\n".join(files[:500]) + ("\n... (truncated)" if len(files) > 500 else "")


def read_file(ctx: RunContext[AgentDeps], path: str, start_line: int = 1,
              end_line: int | None = None) -> str:
    """Read a file with line numbers. Use start_line/end_line for large files."""
    p = _resolve(ctx, path)
    if not p.is_file():
        raise ModelRetry(f"No such file: {path}")
    lines = p.read_text(errors="replace").splitlines()
    end = min(end_line or len(lines), start_line + MAX_READ_LINES - 1)
    body = "\n".join(f"{i}: {lines[i - 1]}" for i in range(start_line, end + 1) if i <= len(lines))
    more = f"\n... {len(lines) - end} more lines" if end < len(lines) else ""
    return body + more


def search_code(ctx: RunContext[AgentDeps], regex: str, file_pattern: str = "*") -> str:
    """Search file contents with a regular expression. Returns path:line: text matches."""
    try:
        rx = re.compile(regex)
    except re.error as e:
        raise ModelRetry(f"Bad regex: {e}") from e
    hits: list[str] = []
    ws = ctx.deps.workspace
    for rel in ws.iter_files(file_pattern):
        try:
            text = (ws.root / rel).read_text()
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if rx.search(line):
                hits.append(f"{rel}:{n}: {line.strip()[:200]}")
                if len(hits) >= MAX_SEARCH_HITS:
                    return "\n".join(hits) + "\n... (more matches truncated)"
    return "\n".join(hits) or "No matches"


def get_diff(ctx: RunContext[AgentDeps]) -> str:
    """The full diff of this branch against the base branch, including uncommitted work."""
    ws = ctx.deps.workspace
    committed = ws.diff(ctx.deps.config.base_branch)
    pending = ws.git("diff", "HEAD")
    return (committed + pending)[-60000:] or "No changes"


# -- write -------------------------------------------------------------------------------
def write_file(ctx: RunContext[AgentDeps], path: str, content: str) -> str:
    """Create or overwrite a file with the full content given."""
    p = _resolve(ctx, path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return f"Wrote {path} ({len(content.splitlines())} lines)"


def replace_in_file(ctx: RunContext[AgentDeps], path: str, old: str, new: str) -> str:
    """Replace one exact occurrence of `old` with `new` in a file."""
    p = _resolve(ctx, path)
    if not p.is_file():
        raise ModelRetry(f"No such file: {path}")
    text = p.read_text()
    count = text.count(old)
    if count != 1:
        raise ModelRetry(f"`old` must match exactly once in {path}; it matched {count} times")
    p.write_text(text.replace(old, new))
    return f"Edited {path}"


def delete_file(ctx: RunContext[AgentDeps], path: str) -> str:
    """Delete a file."""
    p = _resolve(ctx, path)
    if not p.is_file():
        raise ModelRetry(f"No such file: {path}")
    p.unlink()
    return f"Deleted {path}"


# -- commands (fixed, from config; agents cannot run arbitrary shell) ----------------------
def _run(ctx: RunContext[AgentDeps], cmd: str | None, what: str) -> str:
    if not cmd:
        return f"No {what} command is configured."
    commands = ctx.deps.config.commands
    setup = ctx.deps.workspace.sync_dependencies(commands.setup, commands.timeout_seconds)
    if setup and not setup.passed:
        return f"Installing dependencies FAILED (`{setup.command}`)\n{setup.output}"
    report = ctx.deps.workspace.sh(cmd, timeout=commands.timeout_seconds)
    status = "PASSED" if report.passed else f"FAILED (exit {report.exit_code})"
    return f"{what} {status}\n{report.output}"


def run_unit_tests(ctx: RunContext[AgentDeps]) -> str:
    """Run the repository's unit test command and return the result."""
    return _run(ctx, ctx.deps.config.commands.unit_tests, "Unit tests")


def run_integration_tests(ctx: RunContext[AgentDeps]) -> str:
    """Run the repository's integration test command and return the result."""
    return _run(ctx, ctx.deps.config.commands.integration_tests, "Integration tests")


def run_lint(ctx: RunContext[AgentDeps]) -> str:
    """Run the repository's lint command and return the result."""
    return _run(ctx, ctx.deps.config.commands.lint, "Lint")


READ_TOOLS = [list_files, read_file, search_code, get_diff]
WRITE_TOOLS = [write_file, replace_in_file, delete_file]
