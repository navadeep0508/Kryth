# KRYTH — Demo Recording Scripts

Recording target: **1920×1080 (16:9), 30fps or 60fps**, clean desktop wallpaper, light-mode KRYTH window maximized or snapped consistently, **no API keys, tokens, emails, or personal paths visible**.

---

## 1. KRYTH Product Overview (`60–90s`)

- **0:00–0:08** — Launch KRYTH. Show `KrythSplashScreen` emblem glow, `2px` progress rail, and real startup stage transitioning smoothly to `KrythHomeScreen`.
- **0:08–0:18** — Pan briefly across the collapsed/expanded left rail (`New Task`, Search `Ctrl+K`, Skills & MCP, Memory & Checkpoints, Settings). Note right panel starts **closed**.
- **0:18–0:40** — Type a realistic read-only repository task into `What should we build?`. Click send (watch neutral → `#165DFF`). Show streaming response and compact 30px tool rows (`glob`, `read`).
- **0:40–0:58** — Trigger a browser task so the context-aware right WebView2 pane slides open automatically. Show tabs, navigation bar, and subtle resting hairline divider.
- **0:58–1:12** — Expand one tool row to show technical details (args, output, duration). Close right panel manually and confirm it stays closed.
- **1:12–1:20** — Clean closing hold on the completed response + `KRYTH — Think. Build. Execute. Verify.`

## 2. Agent Workflow (`45–75s`)

- **0:00–0:10** — Enter a multi-step prompt (e.g., inspect a module, propose a small fix, verify with tests).
- **0:10–0:30** — Capture live streaming reasoning and compact tool group execution (`Read`, `Search`, `Edit`).
- **0:30–0:50** — Show an honest error/retry recovery pill (`Retrying with a different approach`) expanding cleanly to Markdown.
- **0:50–1:05** — Show the final verified response and checkpoint entry.

## 3. Browser Integration (`45–60s`)

- **0:00–0:08** — Start from a plain chat with the right panel **closed**.
- **0:08–0:20** — Run a browser navigation action; show the WebView2 pane opening automatically.
- **0:20–0:38** — Switch tabs, use back/forward/reload, and highlight Ask KRYTH / element picker chrome.
- **0:38–0:50** — Resize the split pane horizontally to verify responsive layout without clipping, then close the pane.

## 4. Tool Execution (`45–60s`)

- **0:00–0:10** — Show default collapsed 30px tool rows in sequence.
- **0:10–0:25** — Expand one successful row to inspect arguments, monospace output, and scroll area.
- **0:25–0:42** — Trigger a failing or `RETRY_BLOCKED` tool call; highlight the red `×` icon (never a green checkmark), subtle red tint, and compact error text with no empty `Output:` block.
- **0:42–0:55** — Expand a collapsed Loop Breaker / Failure Learning pill to show rendered Markdown.

## 5. Skills & MCP (`45–60s`)

- **0:00–0:15** — Open **Skills** management view; scroll built-in/installed skills and toggle the shared `<Switch />` (`36×20px`, `#165DFF`).
- **0:15–0:35** — Switch to **MCP** servers; demonstrate search and lazy activation status badges grounded in real server state.
- **0:35–0:50** — Return to chat and show a skill lookup or tool discovery call.

## 6. Installation & First Launch (`45–60s`)

- **0:00–0:18** — Double-click `KRYTH-Setup-v0.1.0-x64.exe` (current-user NSIS install, no admin required).
- **0:18–0:32** — Launch KRYTH; show splash screen startup rail (`v0.1.0`).
- **0:32–0:50** — Walk through `OnboardingShell` (`max-w-[560px]` centered card): provider setup (mask API key!) → workspace selection → keyboard navigation (`Enter`/`Esc`).
- **0:50–0:58** — Land on `What should we build?`.

## 7. KRYTH Architecture Overview (`45–60s`)

- Walkthrough built from the Mermaid diagrams in [`../media/diagrams/`](../media/diagrams/):
  1. `overall-architecture.md` (Tauri 2 + React + Rust + Python sidecar)
  2. `tool-execution-lifecycle.md` (validation → fingerprinting → `RETRY_BLOCKED` → recovery)
  3. `browser-architecture.md` (on-demand WebView2 + light chrome isolation)
  4. `memory-and-checkpoints.md` (verified KV memory + Shadow-Git)

## 8. Short Social Teaser (`10–15s`)

- **0:00–0:03** — Emblem glow + `KRYTH` + `Think. Build. Execute. Verify.`
- **0:03–0:06** — Prompt typed into `What should we build?` + `#165DFF` send.
- **0:06–0:10** — Compact tool rows + honest red `RETRY_BLOCKED` + right browser pane gliding open.
- **0:10–0:13** — Closing lockup: `Windows x64 · v0.1.0 · github.com/navadeep0508/Kryth`.
