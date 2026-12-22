from __future__ import annotations

from typing import Any


PROVIDER_CATALOG: dict[str, dict[str, Any]] = {
    "nvidia": {
        "id": "nvidia", "name": "NVIDIA NIM", "protocol": "openai-compat",
        "base_url": "https://integrate.api.nvidia.com/v1", "env_var": "NVIDIA_API_KEY",
        "get_api_key_url": "https://build.nvidia.com/explore/discover", "has_free_tier": True,
        "is_local": False,
        "default_models": ["nvidia/llama-3.3-nemotron-super-49b-v1.5"],
    },
    "groq": {
        "id": "groq", "name": "Groq", "protocol": "openai-compat",
        "base_url": "https://api.groq.com/openai/v1", "env_var": "GROQ_API_KEY",
        "get_api_key_url": "https://console.groq.com/keys", "has_free_tier": True,
        "is_local": False,
        "default_models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
    },
    "google": {
        "id": "google", "name": "Google Gemini", "protocol": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta", "env_var": "GEMINI_API_KEY",
        "get_api_key_url": "https://aistudio.google.com/apikey", "has_free_tier": True,
        "is_local": False,
        "default_models": ["gemini-2.5-flash", "gemini-2.5-pro"],
    },
    "openrouter": {
        "id": "openrouter", "name": "OpenRouter", "protocol": "openai-compat",
        "base_url": "https://openrouter.ai/api/v1", "env_var": "OPENROUTER_API_KEY",
        "get_api_key_url": "https://openrouter.ai/settings/keys", "has_free_tier": True,
        "is_local": False,
        "default_models": [
            "nvidia/nemotron-nano-9b-v2:free",
            "meta-llama/llama-3.3-70b-instruct:free",
            "google/gemma-3-27b-it:free",
        ],
    },
    "openai": {
        "id": "openai", "name": "OpenAI", "protocol": "openai-responses",
        "base_url": "https://api.openai.com/v1", "env_var": "OPENAI_API_KEY",
        "get_api_key_url": "https://platform.openai.com/api-keys", "has_free_tier": False,
        "is_local": False,
        "default_models": ["gpt-4o", "gpt-4o-mini", "o3-mini"],
    },
    "anthropic": {
        "id": "anthropic", "name": "Anthropic", "protocol": "anthropic",
        "base_url": "https://api.anthropic.com/v1", "env_var": "ANTHROPIC_API_KEY",
        "get_api_key_url": "https://console.anthropic.com/settings/keys", "has_free_tier": False,
        "is_local": False,
        "default_models": ["claude-sonnet-4", "claude-3-7-sonnet-latest"],
    },
    "deepseek": {
        "id": "deepseek", "name": "DeepSeek", "protocol": "openai-compat",
        "base_url": "https://api.deepseek.com/v1", "env_var": "DEEPSEEK_API_KEY",
        "get_api_key_url": "https://platform.deepseek.com/api_keys", "has_free_tier": False,
        "is_local": False,
        "default_models": ["deepseek-chat", "deepseek-reasoner"],
    },
    "xai": {
        "id": "xai", "name": "xAI", "protocol": "openai-compat",
        "base_url": "https://api.x.ai/v1", "env_var": "XAI_API_KEY",
        "get_api_key_url": "https://console.x.ai", "has_free_tier": False,
        "is_local": False,
        "default_models": ["grok-3", "grok-3-mini"],
    },
    "mistral": {
        "id": "mistral", "name": "Mistral", "protocol": "openai-compat",
        "base_url": "https://api.mistral.ai/v1", "env_var": "MISTRAL_API_KEY",
        "get_api_key_url": "https://console.mistral.ai/api-keys", "has_free_tier": True,
        "is_local": False,
        "default_models": ["mistral-large-latest", "mistral-small-latest"],
    },
    "ollama": {
        "id": "ollama", "name": "Ollama", "protocol": "openai-compat",
        "base_url": "http://localhost:11434/v1", "env_var": None,
        "get_api_key_url": "https://ollama.com/download", "has_free_tier": True,
        "is_local": True,
        "default_models": ["llama3.2", "qwen2.5-coder"],
    },
    "lmstudio": {
        "id": "lmstudio", "name": "LM Studio", "protocol": "openai-compat",
        "base_url": "http://localhost:1234/v1", "env_var": None,
        "get_api_key_url": "https://lmstudio.ai", "has_free_tier": True,
        "is_local": True,
        "default_models": ["local-model"],
    },
}


def catalog_provider(provider_id: str) -> dict[str, Any] | None:
    return PROVIDER_CATALOG.get(provider_id)

