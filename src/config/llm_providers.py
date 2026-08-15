"""
LLM provider registry — one place to add a new model provider.

BaseAgent builds its chat client by looking up settings.LLM_PROVIDER here
instead of hardcoding a specific LangChain chat class. Every provider in
PROVIDERS exposes the same shape (LangChain's BaseChatModel: .invoke() ->
AIMessage with .content), so nothing outside this file needs to know which
provider is active — call_llm() in base_agent.py is provider-agnostic.

To add a new provider (e.g. Claude/Anthropic):
  1. `pip install langchain-anthropic` (add it to requirements.txt / pyproject.toml too).
  2. Add one ProviderSpec entry below with its default model tiers and a
     build_client() that returns a LangChain chat model.
  3. Add ANTHROPIC_API_KEY handling in settings.py the same way the existing
     providers are handled.
No changes needed anywhere else — BaseAgent and every agent that calls
call_llm() keep working unmodified.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from langchain_core.language_models.chat_models import BaseChatModel


@dataclass(frozen=True)
class ProviderSpec:
    """Everything BaseAgent needs to build a chat client for one provider."""

    #: Env var name holding this provider's API key.
    api_key_env: str
    #: Default model id per size tier, used when the matching
    #: MODEL_SMALL/MEDIUM/LARGE env var is not set.
    default_models: dict[str, str]
    #: (model_name, api_key) -> a LangChain chat model exposing .invoke().
    build_client: Callable[[str, str], BaseChatModel]


def _build_openai(model: str, api_key: str) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(model=model, api_key=api_key, timeout=60, max_retries=0)


def _build_groq(model: str, api_key: str) -> BaseChatModel:
    from langchain_groq import ChatGroq

    return ChatGroq(model=model, api_key=api_key, timeout=60, max_retries=0)


def _build_gemini(model: str, api_key: str) -> BaseChatModel:
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(model=model, google_api_key=api_key, max_retries=0)


#: provider name (settings.LLM_PROVIDER) -> its ProviderSpec.
PROVIDERS: dict[str, ProviderSpec] = {
    "openai": ProviderSpec(
        api_key_env="OPENAI_API_KEY",
        default_models={
            "small": "gpt-4o-mini",
            "medium": "gpt-4o",
            "large": "gpt-4o",
        },
        build_client=_build_openai,
    ),
    "groq": ProviderSpec(
        api_key_env="GROQ_API_KEY",
        default_models={
            "small": "openai/gpt-oss-120b",
            "medium": "openai/gpt-oss-120b",
            "large": "openai/gpt-oss-120b",
        },
        build_client=_build_groq,
    ),
    "gemini": ProviderSpec(
        api_key_env="GEMINI_API_KEY",
        default_models={
            "small": "gemini-2.5-flash",
            "medium": "gemini-2.5-pro",
            "large": "gemini-2.5-pro",
        },
        build_client=_build_gemini,
    ),
}


def get_provider(name: str) -> ProviderSpec:
    """Look up a provider by name, raising a clear error for a typo/unknown one."""
    try:
        return PROVIDERS[name]
    except KeyError:
        known = ", ".join(sorted(PROVIDERS))
        raise ValueError(f"Unknown LLM_PROVIDER '{name}'. Available: {known}.") from None
