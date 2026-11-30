"""Налаштування: провайдер ШІ, ключі, шлях до бази.

Значення беруться зі змінних середовища (.env локально)
або з секретів Streamlit Cloud під час деплою.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

# Усі три провайдери мають OpenAI-сумісний API, тому код агента однаковий.
# провайдер: (base_url, змінна з ключем, типова модель)
PROVIDERS: dict[str, tuple[str, str | None, str]] = {
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai/",
        "GEMINI_API_KEY",
        "gemini-3.1-flash-lite",
    ),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "llama-3.3-70b-versatile"),
    "ollama": ("http://localhost:11434/v1", None, "qwen2.5:7b"),
}


def setting(name: str, default: str | None = None) -> str | None:
    """Змінна середовища, а якщо її немає, секрет Streamlit."""
    value = os.getenv(name)
    if value:
        return value
    try:
        import streamlit as st

        return st.secrets.get(name, default)
    except Exception:
        return default


# Запасні моделі, якщо основна перевантажена (503) або недоступна.
# Безкоштовний тариф Gemini регулярно віддає 503 у години пік.
FALLBACK_MODELS: dict[str, list[str]] = {
    "gemini": ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.1-flash-lite-preview"],
    "groq": [],
    "ollama": [],
}


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    base_url: str
    api_key: str
    model: str
    fallback_models: tuple[str, ...] = ()


class ConfigError(RuntimeError):
    """Не вистачає налаштувань (наприклад, ключа)."""


def llm_config() -> LLMConfig:
    provider = (setting("LLM_PROVIDER", "gemini") or "gemini").strip().lower()
    if provider not in PROVIDERS:
        raise ConfigError(
            f"Невідомий LLM_PROVIDER '{provider}'. Можливі: {', '.join(PROVIDERS)}"
        )
    base_url, key_name, default_model = PROVIDERS[provider]
    if key_name:
        api_key = setting(key_name)
        if not api_key:
            raise ConfigError(
                f"Немає {key_name}. Локально додайте його у файл .env (див. .env.example), "
                "на Streamlit Cloud: Manage app → Settings → Secrets."
            )
    else:
        api_key = "ollama"  # локальному Ollama ключ не потрібен, але SDK вимагає рядок
    model = setting("LLM_MODEL") or default_model
    custom = setting("LLM_FALLBACK_MODELS")  # через кому; порожньо = типовий список
    fallbacks = [m.strip() for m in custom.split(",")] if custom else FALLBACK_MODELS[provider]
    fallbacks = tuple(m for m in fallbacks if m and m != model)
    return LLMConfig(provider, base_url, api_key, model, fallbacks)


def data_mode() -> str:
    mode = (setting("DATA_MODE", "demo") or "demo").strip().lower()
    return "real" if mode == "real" else "demo"


def db_path(mode: str | None = None) -> Path:
    mode = mode or data_mode()
    return DATA_DIR / ("mono.db" if mode == "real" else "demo.db")
