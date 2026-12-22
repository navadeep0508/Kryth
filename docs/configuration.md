# KRYTH Configuration

## Model Providers
Configure providers in **Settings → Models & Keys** or during first-run onboarding. Supported provider profiles include OpenRouter, OpenAI, Anthropic, Google, Groq, NVIDIA, DeepSeek, Mistral, Together, Fireworks, Cerebras, Ollama, LM Studio, and custom OpenAI-compatible endpoints.

## Execution & Workspace
- **Current workspace:** Change anytime in **Settings → General** via **Change**.
- **Execution Mode:** `Autonomous Agent` (`auto`), `Code & Diff` (`accept-edits`), `Audit & Verify` (`plan`), or `Manual` (`manual`) in **Settings → Agent**.
- **Reasoning / Thinking Stream:** Toggle collapsible step-by-step reasoning display.
- **Compact Conversation Context:** Summarize older turns to free context space.

## Environment Variables
- `API_KEY` and `BASE_URL` can override saved credentials/endpoint when launching the Python bridge.
- Never commit `.env` files, API keys, or `.kryth/` runtime state.
