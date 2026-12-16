"""Scripted models for agent tests."""

from __future__ import annotations

from typing import Any

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel


def scripted(tool_calls: list[tuple[str, dict[str, Any]]], output: dict[str, Any]) -> FunctionModel:
    """A model that makes the given tool calls once, then returns ``output``."""

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returned = sum(isinstance(p, ToolReturnPart) for m in messages for p in m.parts)
        # Each agent run starts fresh, so count only this run's tool returns.
        if returned < len(tool_calls):
            name, args = tool_calls[returned]
            return ModelResponse(parts=[ToolCallPart(name, args)])
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, output)])

    return FunctionModel(fn)
