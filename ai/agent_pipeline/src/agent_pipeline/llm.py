"""Model factory: turns a config string into a Pydantic AI model from any provider."""

from __future__ import annotations

import os

from pydantic_ai.models import Model, infer_model

from .config import PipelineConfig, ProviderConfig


def build_model(spec: str, providers: dict[str, ProviderConfig] | None = None) -> Model:
    """Build a model from ``<provider>:<model name>``.

    Built-in Pydantic AI providers (``openai``, ``anthropic``, ``google``, ``groq``,
    ``mistral``, ``bedrock``, ...) are passed straight through. A provider name declared in
    config under ``providers`` becomes an OpenAI-compatible client with a custom base URL,
    which covers self-hosted servers such as vLLM, Ollama, LM Studio and TGI.
    """
    providers = providers or {}
    prefix, sep, name = spec.partition(":")
    if sep and prefix in providers:
        return _openai_compatible(name, providers[prefix])
    return infer_model(spec)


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
    return build_model(getattr(config.models, agent), config.providers)
