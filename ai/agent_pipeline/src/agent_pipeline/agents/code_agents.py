"""Coding, integration test and validation agents."""

from __future__ import annotations

from pydantic_ai import Agent

from ..models import CodeChange, IntegrationResult, ValidationReport
from ..prompts import load_prompt
from ..tools import (
    READ_TOOLS,
    WRITE_TOOLS,
    AgentDeps,
    run_integration_tests,
    run_lint,
    run_unit_tests,
)

coding_agent = Agent(
    output_type=CodeChange,
    deps_type=AgentDeps,
    instructions=load_prompt("coding"),
    tools=[*READ_TOOLS, *WRITE_TOOLS, run_unit_tests, run_lint],
    name="coding",
)

integration_agent = Agent(
    output_type=IntegrationResult,
    deps_type=AgentDeps,
    instructions=load_prompt("integration"),
    tools=[*READ_TOOLS, *WRITE_TOOLS, run_unit_tests, run_integration_tests, run_lint],
    name="integration",
)

# Read-only on purpose: the validator judges, it never edits.
validation_agent = Agent(
    output_type=ValidationReport,
    deps_type=AgentDeps,
    instructions=load_prompt("validation"),
    tools=READ_TOOLS,
    name="validation",
)
