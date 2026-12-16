"""Language guidelines reach the coding agents' instructions."""

from pathlib import Path

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_pipeline.agents.code_agents import coding_agent, integration_agent, validation_agent
from agent_pipeline.config import CommandsConfig, PipelineConfig
from agent_pipeline.prompts import available_languages, detect_language, language_guide
from agent_pipeline.tools import AgentDeps
from agent_pipeline.workspace import Workspace

OUTPUTS = {
    "coding": {"summary": "s", "files_changed": [], "criteria_addressed": [], "tests_added": []},
    "integration": {"summary": "s"},
    "validation": {"criteria": [], "summary": "s"},
}


def _instructions_seen(agent, root: Path, language: str | None) -> str:
    seen: list[str] = []

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(info.instructions or "")
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, OUTPUTS[agent.name])])

    cfg = PipelineConfig(repo="a/b", language=language, commands=CommandsConfig(unit_tests="true"))
    agent.run_sync("go", model=FunctionModel(fn), deps=AgentDeps(Workspace(root), cfg))
    return seen[0]


def test_python_guide_is_available():
    assert "python" in available_languages()
    guide = language_guide("python")
    assert "Design patterns" in guide
    assert "Validation with Pydantic (required)" in guide
    for part in ("__main__.py", "controller.py", "service.py", "repository.py", "config.py"):
        assert part in guide
    assert language_guide("cobol") == ""


def test_detects_python_from_pyproject(tmp_path):
    assert detect_language(tmp_path) is None
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    assert detect_language(tmp_path) == "python"


@pytest.mark.parametrize("agent", [coding_agent, integration_agent, validation_agent])
def test_python_repo_gets_python_guidelines(agent, tmp_path):
    (tmp_path / "pyproject.toml").write_text("")
    assert "## Python guidelines" in _instructions_seen(agent, tmp_path, None)


def test_non_python_repo_gets_no_language_guidelines(tmp_path):
    instructions = _instructions_seen(coding_agent, tmp_path, None)
    assert "Clean code rules" in instructions
    assert "## Python guidelines" not in instructions


def test_language_can_be_set_or_turned_off(tmp_path):
    assert "## Python guidelines" in _instructions_seen(coding_agent, tmp_path, "python")
    (tmp_path / "pyproject.toml").write_text("")
    assert "## Python guidelines" not in _instructions_seen(coding_agent, tmp_path, "none")
