import type { KrythProviderInfo, KrythProviderModel } from "./krythClient";

export const PREDEFINED_PROVIDER_IDS = [
  "nvidia",
  "groq",
  "google",
  "openrouter",
  "openai",
  "anthropic",
  "deepseek",
  "xai",
  "mistral",
  "ollama",
  "lmstudio",
] as const;

export const PROVIDER_CATALOG: KrythProviderInfo[] = [
  { id: "nvidia", name: "NVIDIA NIM", protocol: "openai-compat", base_url: "https://integrate.api.nvidia.com/v1", env_var: "NVIDIA_API_KEY", get_api_key_url: "https://build.nvidia.com/explore/discover", has_free_tier: true, is_local: false, status: "disconnected", models: ["nvidia/llama-3.3-nemotron-super-49b-v1.5"], enabled_model_count: 0 },
  { id: "groq", name: "Groq", protocol: "openai-compat", base_url: "https://api.groq.com/openai/v1", env_var: "GROQ_API_KEY", get_api_key_url: "https://console.groq.com/keys", has_free_tier: true, is_local: false, status: "disconnected", models: ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"], enabled_model_count: 0 },
  { id: "google", name: "Google Gemini", protocol: "gemini", base_url: "https://generativelanguage.googleapis.com/v1beta", env_var: "GEMINI_API_KEY", get_api_key_url: "https://aistudio.google.com/apikey", has_free_tier: true, is_local: false, status: "disconnected", models: ["gemini-2.5-flash", "gemini-2.5-pro"], enabled_model_count: 0 },
  { id: "openrouter", name: "OpenRouter", protocol: "openai-compat", base_url: "https://openrouter.ai/api/v1", env_var: "OPENROUTER_API_KEY", get_api_key_url: "https://openrouter.ai/settings/keys", has_free_tier: true, is_local: false, status: "disconnected", models: ["nvidia/nemotron-nano-9b-v2:free", "meta-llama/llama-3.3-70b-instruct:free", "google/gemma-3-27b-it:free"], enabled_model_count: 0 },
  { id: "openai", name: "OpenAI", protocol: "openai-responses", base_url: "https://api.openai.com/v1", env_var: "OPENAI_API_KEY", get_api_key_url: "https://platform.openai.com/api-keys", has_free_tier: false, is_local: false, status: "disconnected", models: ["gpt-4o", "gpt-4o-mini", "o3-mini"], enabled_model_count: 0 },
  { id: "anthropic", name: "Anthropic", protocol: "anthropic", base_url: "https://api.anthropic.com/v1", env_var: "ANTHROPIC_API_KEY", get_api_key_url: "https://console.anthropic.com/settings/keys", has_free_tier: false, is_local: false, status: "disconnected", models: ["claude-sonnet-4", "claude-3-7-sonnet-latest"], enabled_model_count: 0 },
  { id: "deepseek", name: "DeepSeek", protocol: "openai-compat", base_url: "https://api.deepseek.com/v1", env_var: "DEEPSEEK_API_KEY", get_api_key_url: "https://platform.deepseek.com/api_keys", has_free_tier: false, is_local: false, status: "disconnected", models: ["deepseek-chat", "deepseek-reasoner"], enabled_model_count: 0 },
  { id: "xai", name: "xAI", protocol: "openai-compat", base_url: "https://api.x.ai/v1", env_var: "XAI_API_KEY", get_api_key_url: "https://console.x.ai", has_free_tier: false, is_local: false, status: "disconnected", models: ["grok-3", "grok-3-mini"], enabled_model_count: 0 },
  { id: "mistral", name: "Mistral", protocol: "openai-compat", base_url: "https://api.mistral.ai/v1", env_var: "MISTRAL_API_KEY", get_api_key_url: "https://console.mistral.ai/api-keys", has_free_tier: true, is_local: false, status: "disconnected", models: ["mistral-large-latest", "mistral-small-latest"], enabled_model_count: 0 },
  { id: "ollama", name: "Ollama", protocol: "openai-compat", base_url: "http://localhost:11434/v1", env_var: null, get_api_key_url: "https://ollama.com/download", has_free_tier: true, is_local: true, status: "disconnected", models: ["llama3.2", "qwen2.5-coder"], enabled_model_count: 0 },
  { id: "lmstudio", name: "LM Studio", protocol: "openai-compat", base_url: "http://localhost:1234/v1", env_var: null, get_api_key_url: "https://lmstudio.ai", has_free_tier: true, is_local: true, status: "disconnected", models: ["local-model"], enabled_model_count: 0 },
];

export function providerKey(provider: KrythProviderInfo): string {
  return String(provider.id ?? provider.name ?? "").trim();
}

export function isProviderConnected(provider: KrythProviderInfo): boolean {
  // "Connected" may only be claimed after a real check passed — key presence
  // alone (env or saved) is not a connection.
  return provider.connected === true || provider.status === "connected";
}

/**
 * Seed from the local catalog and layer live bridge status on top.
 * A failed or empty provider.list must never erase the known providers.
 */
export function mergeProviderList(rpc?: KrythProviderInfo[] | null): KrythProviderInfo[] {
  if (!Array.isArray(rpc) || rpc.length === 0) {
    return PROVIDER_CATALOG.map((provider) => ({ ...provider }));
  }
  const used = new Set<number>();
  const findMatch = (seed: KrythProviderInfo): KrythProviderInfo | undefined => {
    const seedKey = providerKey(seed).toLowerCase();
    return rpc.find((item, index) => {
      if (used.has(index)) return false;
      const itemKey = providerKey(item).toLowerCase();
      const itemName = String(item.name ?? "").toLowerCase();
      return itemKey === seedKey || itemName === seed.name.toLowerCase();
    });
  };
  const merged: KrythProviderInfo[] = PROVIDER_CATALOG.map((seed) => {
    const match = findMatch(seed);
    if (!match) return { ...seed };
    const index = rpc.indexOf(match);
    used.add(index);
    return { ...seed, ...match, id: providerKey(match) || seed.id };
  });
  rpc.forEach((item, index) => {
    if (used.has(index)) return;
    const key = providerKey(item).toLowerCase();
    if (PROVIDER_CATALOG.some((seed) => providerKey(seed).toLowerCase() === key)) return;
    merged.push({ ...item, id: providerKey(item) || item.name });
  });
  return merged;
}

export function normalizeProviderModels(
  provider: Pick<KrythProviderInfo, "models" | "providerModels"> | null | undefined,
): KrythProviderModel[] {
  const raw: Array<string | KrythProviderModel> = Array.isArray(provider?.providerModels)
    ? provider!.providerModels
    : Array.isArray(provider?.models)
      ? provider!.models
      : [];
  const seen = new Set<string>();
  const out: KrythProviderModel[] = [];
  for (const item of raw) {
    const model: KrythProviderModel | null =
      typeof item === "string"
        ? item.trim()
          ? { model_id: item.trim(), name: item.trim(), enabled: true, source: "fallback" }
          : null
        : item && typeof item === "object" && (item.model_id || item.name)
          ? {
              ...item,
              model_id: String(item.model_id || item.name).trim(),
              name: String(item.name || item.model_id).trim(),
              enabled: item.enabled !== false,
            }
          : null;
    if (!model || !model.model_id || seen.has(model.model_id)) continue;
    seen.add(model.model_id);
    out.push(model);
  }
  return out;
}

export type ProviderErrorKind =
  | "Authentication failed"
  | "Network error"
  | "Invalid configuration"
  | "Provider unavailable";

/** Map low-level bridge or HTTP errors to the user-facing categories. */
export function classifyProviderError(message?: string | null, statusCode?: number | null): string {
  const text = String(message ?? "").toLowerCase();
  const code = typeof statusCode === "number" ? statusCode : null;
  if (
    code === 401 ||
    code === 403 ||
    text.includes("401") ||
    text.includes("403") ||
    text.includes("invalid api key") ||
    text.includes("unauthorized") ||
    text.includes("authentication") ||
    text.includes("api key")
  ) {
    return "Authentication failed";
  }
  if (
    code === 400 ||
    code === 404 ||
    code === 422 ||
    text.includes("base url") ||
    text.includes("not found") ||
    text.includes("invalid configuration") ||
    text.includes("model is required") ||
    text.includes("provider, base url")
  ) {
    return "Invalid configuration";
  }
  if (
    code === 429 ||
    (code !== null && code >= 500) ||
    text.includes("429") ||
    text.includes("rate limit") ||
    text.includes("quota") ||
    text.includes("unavailable") ||
    text.includes("503")
  ) {
    return "Provider unavailable";
  }
  if (
    text.includes("connection error") ||
    text.includes("connection failed") ||
    text.includes("timeout") ||
    text.includes("network") ||
    text.includes("connect") ||
    text.includes("getaddrinfo") ||
    text.includes("dns") ||
    text.includes("econn") ||
    text.includes("fetch failed")
  ) {
    return "Network error";
  }
  return String(message ?? "").trim() || "Connection failed";
}
