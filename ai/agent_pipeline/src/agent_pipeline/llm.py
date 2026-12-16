"""Model factory: turns a config string into a Pydantic AI model from any provider."""

from __future__ import annotations

import os
from typing import Any, cast

from pydantic_ai.models import Model, infer_model
from pydantic_ai.settings import ModelSettings, merge_model_settings

from .config import Effort, PipelineConfig, ProviderConfig


def build_model(spec: str, providers: dict[str, ProviderConfig] | None = None,
                reasoning: Effort | None = None, cache_key: str | None = None) -> Model:
    """Build a model from ``<provider>:<model name>``.

    Built-in Pydantic AI providers (``openai``, ``anthropic``, ``google``, ``groq``,
    ``mistral``, ``bedrock``, ...) are passed straight through. A provider name declared in
    config under ``providers`` becomes an OpenAI-compatible client with a custom base URL,
    which covers self-hosted servers such as vLLM, Ollama, LM Studio and TGI.

    ``reasoning`` becomes the model's default ``thinking`` setting, which Pydantic AI maps to
    each provider's own reasoning or thinking-effort option.

    Prompt caching is always on. Each agent works in a tool loop that resends the whole
    conversation on every request, and cached input costs about a tenth of fresh input.
    ``cache_key`` keeps an agent's requests on the same OpenAI cache, which raises hit rates.
    """
    providers = providers or {}
    prefix, sep, name = spec.partition(":")
    if sep and prefix in providers:
        model = _openai_compatible(name, providers[prefix])
    else:
        model = infer_model(spec)
    extra: dict[str, Any] = {"cache": True}
    if reasoning is not None:
        extra["thinking"] = reasoning
    if cache_key:
        extra["openai_prompt_cache_key"] = cache_key  # other providers ignore openai_ settings
    # Model defaults are merged into every request made with this model.
    model._settings = merge_model_settings(model.settings, cast(ModelSettings, extra))
    return model


def _openai_compatible(model_name: str, provider: ProviderConfig) -> Model:
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    api_key = os.environ.get(provider.api_key_env) if provider.api_key_env else None
    # Many self-hosted servers ignore the key, but the OpenAI client requires a value.
    return OpenAIChatModel(
        model_name,
        provider=OpenAIProvider(base_url=provider.base_url, api_key=api_key or "not-needed"),
    )


def model_for(config: PipelineConfig, agent: str) -> Model:
    return build_model(getattr(config.models, agent), config.providers,
                       config.reasoning.for_agent(agent), cache_key=f"{config.repo}:{agent}")
