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
