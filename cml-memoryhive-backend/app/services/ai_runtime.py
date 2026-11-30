"""Runtime AI provider, model, and budget override helpers."""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models import AIRuntimeConfig


@dataclass(frozen=True)
class ProviderPreset:
    preset: str
    label: str
    provider: str
    default_base_url: str
    default_model: str
    available_models: tuple[str, ...]
    plan_name: str
    requires_api_key: bool
    external: bool


PROVIDER_PRESETS: dict[str, ProviderPreset] = {
    "ollama": ProviderPreset(
        preset="ollama",
        label="Ollama (Local / Self-Hosted)",
        provider="ollama",
        default_base_url="http://localhost:11434",
        default_model="gemma2:2b",
        available_models=("gemma2:2b", "llama3.2:3b", "qwen2.5:3b", "mistral:7b"),
        plan_name="Local / Self-Hosted (Unlimited)",
        requires_api_key=False,
        external=False,
    ),
    "gemini": ProviderPreset(
        preset="gemini",
        label="Google Gemini",
        provider="gemini",
        default_base_url="https://generativelanguage.googleapis.com/v1beta",
        default_model="gemini-2.5-flash",
        available_models=("gemini-2.5-flash", "gemini-3.6-flash", "gemini-2.0-flash", "gemini-1.5-flash"),
        plan_name="Google Gemini API",
        requires_api_key=True,
        external=False,
    ),
    "openai": ProviderPreset(
        preset="openai",
        label="OpenAI",
        provider="openai_compatible",
        default_base_url="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        available_models=("gpt-4o-mini", "gpt-4o", "gpt-4.1-mini"),
        plan_name="OpenAI API",
        requires_api_key=True,
        external=True,
    ),
    "openrouter": ProviderPreset(
        preset="openrouter",
        label="OpenRouter",
        provider="openrouter",
        default_base_url="https://openrouter.ai/api/v1",
        default_model="google/gemini-2.0-flash-001",
        available_models=(
            "google/gemini-2.0-flash-001",
            "openai/gpt-4o-mini",
            "anthropic/claude-3.5-haiku",
        ),
        plan_name="OpenRouter API",
        requires_api_key=True,
        external=True,
    ),
    "huggingface": ProviderPreset(
        preset="huggingface",
        label="Hugging Face Router",
        provider="huggingface",
        default_base_url="https://router.huggingface.co",
        default_model="Qwen/Qwen2.5-7B-Instruct",
        available_models=(
            "Qwen/Qwen2.5-7B-Instruct",
            "meta-llama/Llama-3.1-8B-Instruct",
        ),
        plan_name="Hugging Face Inference",
        requires_api_key=True,
        external=True,
    ),
}


def _fernet(settings: Settings) -> Fernet:
    key = settings.encryption_key
    raw_str = key.get_secret_value() if hasattr(key, "get_secret_value") else str(key)
    raw = raw_str.encode("utf-8")
    digest = base64.urlsafe_b64encode(hashlib.sha256(raw).digest())
    return Fernet(digest)


def encrypt_api_key(plain: str, settings: Settings) -> str:
    return _fernet(settings).encrypt(plain.encode("utf-8")).decode("utf-8")


def decrypt_api_key(token: str | None, settings: Settings) -> str | None:
    if not token:
        return None
    try:
        return _fernet(settings).decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None


async def load_runtime_config(
    session_factory: async_sessionmaker[AsyncSession],
) -> AIRuntimeConfig | None:
    async with session_factory() as session:
        return await session.get(AIRuntimeConfig, "default")


def apply_runtime_config(
    base_settings: Settings, config: AIRuntimeConfig | None
) -> Settings:
    """Overlay persisted admin AI provider, model, and budget settings."""
    if config is None:
        return base_settings

    updates: dict[str, object] = {
        "ai_daily_token_budget": config.daily_token_budget,
        "ai_monthly_token_budget": config.monthly_token_budget,
        "ai_daily_cost_budget_usd": config.daily_cost_budget_usd,
        "ai_monthly_cost_budget_usd": config.monthly_cost_budget_usd,
        "ai_per_user_daily_token_quota": config.per_user_daily_token_quota,
        "ai_external_content_allowed": config.external_content_allowed,
    }

    api_key = decrypt_api_key(config.encrypted_api_key, base_settings)
    model = (config.model or "").strip() or None
    base_url = (config.base_url or "").strip() or None
    provider = config.provider

    if provider == "gemini":
        resolved_model = model or base_settings.gemini_model or "gemini-2.5-flash"
        route = f"gemini:{resolved_model}"
        updates.update(
            {
                "gemini_enabled": True,
                "gemini_base_url": base_url or base_settings.gemini_base_url,
                "gemini_model": resolved_model,
                "ai_enrichment_route": route,
                "ai_summarization_route": route,
            }
        )
        if api_key:
            updates["gemini_api_key"] = SecretStr(api_key)
    elif provider == "ollama":
        resolved_model = model or base_settings.ollama_model
        route = f"ollama:{resolved_model}"
        updates.update(
            {
                "ollama_enabled": True,
                "ollama_base_url": base_url or base_settings.ollama_base_url,
                "ollama_model": resolved_model,
                "ollama_timeout_seconds": max(base_settings.ollama_timeout_seconds, 120),
                "ai_enrichment_route": route,
                "ai_summarization_route": route,
            }
        )
    elif provider == "openai_compatible":
        resolved_model = model or base_settings.openai_compatible_model or "gemini-2.0-flash"
        resolved_base_url = base_url or base_settings.openai_compatible_base_url or ""
        parsed_host = urlparse(resolved_base_url).hostname
        allowed_hosts = list(base_settings.openai_compatible_allowed_hosts)
        if parsed_host and parsed_host.lower() not in {h.lower() for h in allowed_hosts}:
            allowed_hosts.append(parsed_host.lower())
        route = f"openai_compatible:{resolved_model}"
        updates.update(
            {
                "openai_compatible_enabled": True,
                "openai_compatible_base_url": resolved_base_url,
                "openai_compatible_model": resolved_model,
                "openai_compatible_chat_models": [resolved_model],
                "openai_compatible_allowed_hosts": allowed_hosts,
                "openai_compatible_max_tokens": max(
                    base_settings.openai_compatible_max_tokens, 4096
                ),
                "openai_compatible_deployment_type": "third_party",
                "ai_enrichment_route": route,
                "ai_summarization_route": route,
            }
        )
        if api_key:
            updates["openai_compatible_api_key"] = SecretStr(api_key)
        if config.external_content_allowed:
            allowed = list(base_settings.ai_allowed_external_providers)
            if "openai_compatible" not in allowed:
                allowed.append("openai_compatible")
            updates["ai_allowed_external_providers"] = allowed
    elif provider == "openrouter":
        resolved_model = model or base_settings.openrouter_model or "google/gemini-2.0-flash-001"
        route = f"openrouter:{resolved_model}"
        updates.update(
            {
                "openrouter_enabled": True,
                "openrouter_base_url": base_url or base_settings.openrouter_base_url,
                "openrouter_model": resolved_model,
                "openrouter_allowed_models": [resolved_model],
                "ai_enrichment_route": route,
                "ai_summarization_route": route,
            }
        )
        if api_key:
            updates["openrouter_api_key"] = SecretStr(api_key)
        if config.external_content_allowed:
            allowed = list(base_settings.ai_allowed_external_providers)
            if "openrouter" not in allowed:
                allowed.append("openrouter")
            updates["ai_allowed_external_providers"] = allowed
    elif provider == "huggingface":
        resolved_model = (
            model or base_settings.huggingface_chat_model or "Qwen/Qwen2.5-7B-Instruct"
        )
        route = f"huggingface:{resolved_model}"
        updates.update(
            {
                "huggingface_enabled": True,
                "huggingface_router_url": base_url
                or base_settings.huggingface_router_url,
                "huggingface_chat_model": resolved_model,
                "huggingface_chat_models": [resolved_model],
                "ai_enrichment_route": route,
                "ai_summarization_route": route,
            }
        )
        if api_key:
            updates["huggingface_token"] = SecretStr(api_key)
        if config.external_content_allowed:
            allowed = list(base_settings.ai_allowed_external_providers)
            if "huggingface" not in allowed:
                allowed.append("huggingface")
            updates["ai_allowed_external_providers"] = allowed

    return base_settings.model_copy(update=updates)
