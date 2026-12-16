"""Pipeline configuration, loaded from a YAML file in the target repo."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class ProviderConfig(BaseModel):
    """A named model provider. Used for self-hosted or custom OpenAI-compatible endpoints."""

    type: Literal["openai-compatible"] = "openai-compatible"
    base_url: str
    api_key_env: str | None = None


class ModelsConfig(BaseModel):
    """One model string per agent.

    A value is either a Pydantic AI model string such as ``openai:gpt-5-mini`` or
    ``anthropic:claude-sonnet-5-5``, or ``<provider name>:<model>`` where the provider is
    declared under ``providers``.
    """

    ticket: str = "openai:gpt-6-luna"
    coding: str = "openai:gpt-6.2-sol"
    validation: str = "openai:gpt-6.2-sol"


Effort = Literal["minimal", "low", "medium", "high", "xhigh", "max"] | bool


class ReasoningConfig(BaseModel):
    """Reasoning (thinking) effort per agent, mapped to Pydantic AI's provider-agnostic
    ``thinking`` setting. ``default`` applies to any agent without its own value; ``null``
    leaves the model's own default untouched."""

    default: Effort | None = "low"
    ticket: Effort | None = None
    coding: Effort | None = "medium"
    validation: Effort | None = None

    def for_agent(self, agent: str) -> Effort | None:
        value = getattr(self, agent)
        return self.default if value is None else value


class CommandsConfig(BaseModel):
    setup: str | None = None
    unit_tests: str
    integration_tests: str | None = None
    lint: str | None = None
    timeout_seconds: int = 900


class LimitsConfig(BaseModel):
    tests: int = Field(default=3, description="Coding attempts allowed when the test or lint run fails")
    validation: int = Field(default=2, description="Coding attempts allowed when validation fails")


class PipelineConfig(BaseModel):
    repo: str = Field(description="owner/name of the repo the pipeline works on")
    base_branch: str = "main"
    workdir: str | None = Field(
        default=None,
        description="Existing checkout to work in. If unset, the repo is cloned under .agent-work/.",
    )
    models: ModelsConfig = ModelsConfig()
    providers: dict[str, ProviderConfig] = {}
    reasoning: ReasoningConfig = ReasoningConfig()
    story_labels: list[str] = Field(
        default=["story"],
        description="An issue with any of these labels (plus agent:ready) can be built",
    )
    language: str | None = Field(
        default=None,
        description="Language guidelines for the coding agents (e.g. python). Unset: detect "
                    "from the repo (pyproject.toml etc.). 'none' turns them off.",
    )
    commands: CommandsConfig
    limits: LimitsConfig = LimitsConfig()
    checkpoint_db: str = ".agent-work/checkpoints.sqlite"


def load_config(path: str | os.PathLike[str] = "pipeline.yaml") -> PipelineConfig:
    data = yaml.safe_load(Path(path).read_text()) or {}
    # Allow the repo to be supplied by the CI environment.
    data.setdefault("repo", os.environ.get("GITHUB_REPOSITORY"))
    if os.environ.get("PIPELINE_WORKDIR"):
        data.setdefault("workdir", os.environ["PIPELINE_WORKDIR"])
    return PipelineConfig.model_validate(data)
