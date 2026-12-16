from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.test import TestModel

from agent_pipeline.config import ProviderConfig
from agent_pipeline.llm import build_model


def test_builtin_model_string_passes_through():
    assert isinstance(build_model("test"), TestModel)


def test_named_provider_is_openai_compatible(monkeypatch):
    monkeypatch.setenv("LOCAL_KEY", "abc")
    model = build_model(
        "local:qwen3-coder",
        {"local": ProviderConfig(base_url="http://localhost:8000/v1", api_key_env="LOCAL_KEY")},
    )
    assert isinstance(model, OpenAIChatModel)
    assert model.model_name == "qwen3-coder"
    assert str(model.client.base_url).startswith("http://localhost:8000/v1")


def test_openai_prefix_not_treated_as_custom(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    model = build_model("openai:gpt-5-mini", {"local": ProviderConfig(base_url="http://h/v1")})
    assert model.model_name == "gpt-5-mini"


def test_reasoning_is_medium_for_coding_low_elsewhere_and_overridable(monkeypatch):
    from agent_pipeline.config import CommandsConfig, PipelineConfig, ReasoningConfig
    from agent_pipeline.llm import model_for

    cfg = PipelineConfig(repo="a/b", commands=CommandsConfig(unit_tests="true"),
                         models={"ticket": "test", "coding": "test", "integration": "test",
                                 "validation": "test"})
    assert model_for(cfg, "coding").settings["thinking"] == "medium"
    for agent in ("ticket", "integration", "validation"):
        assert model_for(cfg, agent).settings["thinking"] == "low"

    cfg.reasoning = ReasoningConfig(validation="high")
    assert model_for(cfg, "validation").settings["thinking"] == "high"

    cfg.reasoning = ReasoningConfig(default=None, coding=None)
    assert "thinking" not in model_for(cfg, "coding").settings


def test_prompt_caching_is_on_with_a_key_per_agent():
    from agent_pipeline.config import CommandsConfig, PipelineConfig
    from agent_pipeline.llm import model_for

    cfg = PipelineConfig(repo="a/b", commands=CommandsConfig(unit_tests="true"),
                         models={"ticket": "test", "coding": "test", "integration": "test",
                                 "validation": "test"})
    settings = model_for(cfg, "coding").settings
    assert settings["cache"] is True
    assert settings["openai_prompt_cache_key"] == "a/b:coding"


def test_reasoning_reaches_the_openai_request(monkeypatch):
    """Reasoning effort and the prompt cache key reach the OpenAI request."""
    import json

    import httpx
    from openai import AsyncOpenAI
    from pydantic_ai import Agent
    from pydantic_ai.providers.openai import OpenAIProvider

    from agent_pipeline import llm

    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={
            "id": "x", "object": "chat.completion", "created": 0, "model": sent["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "ok"}}],
        })

    client = AsyncOpenAI(api_key="k", base_url="http://llm.test/v1",
                         http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(llm, "infer_model", lambda spec: OpenAIChatModel(
        spec.split(":", 1)[1], provider=OpenAIProvider(openai_client=client)))
    model = build_model("openai:gpt-6.2-sol", reasoning="medium", cache_key="a/b:coding")
    Agent(model).run_sync("hi")
    assert sent["reasoning_effort"] == "medium"
    assert sent["prompt_cache_key"] == "a/b:coding"
