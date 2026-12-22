# Brag Plan: KRYTH

## What is this app?
KRYTH is a Windows AI desktop workspace built with Tauri 2, React, TypeScript, and a local Python WebSocket sidecar that reads your repository, runs tools with recovery and duplicate-call protection, drives an integrated WebView2 browser, and verifies what it changes.

## The angle
Every AI coding tool promises autonomy. KRYTH shows its work inside a quiet, light-mode Windows desktop workspace: compact 30px tool rows, real error states (never a green checkmark on a broken call), duplicate-call blocking (`RETRY_BLOCKED`), Shadow-Git checkpoints, and a context-aware WebView2 browser pane that opens only when needed.

## Hook (first 2.7s)
Minimal white canvas (`#FFFFFF`) with a subtle 5% `#165DFF` radial glow behind KRYTH's crisp sunburst K emblem. Fast arrival: `KRYTH` wordmark + `Think. Build. Execute. Verify.` — calm, confident, unmistakable.

## Key moments (the middle)
- **Workspace prompt entry** — The real home screen copy (`What should we build?`) with a typed task entering the composer and the send button shifting from neutral grey to `#165DFF`.
- **Compact tool execution + trust guardrails** — Sequential 30px tool rows land on beat: `read_file`, `grep`, `edit_file` — plus a red `RETRY_BLOCKED` guardrail card (never a green checkmark on failure) and collapsible Loop Breaker pill.
- **Context-aware WebView2 browser + verified outcome** — The right pane slides open smoothly only when a browser task begins, shows live navigation + Ask KRYTH framing, then resolves to verified completion (`Memory · Checkpoints · Skills · MCP`).

## Outro / punchline
Clean lockup: `KRYTH` · `Think. Build. Execute. Verify.` · `Windows x64 · Tauri 2 + Local Python Sidecar` · `github.com/navadeep0508/Kryth`.

## User flow worth showing
**Entry** (`What should we build?` composer) → **Key action** (compact sequential tool calls, real error/recovery state, context-aware browser pane opening on demand) → **Result** (verified completion summary with checkpoint ready).

## Tone
- Preset: `polished`
- Creative direction: Quiet, high-craft developer desktop launch film — Antigravity / macOS-grade light monochrome precision
- Interpretation: Generous whitespace, sharp typography, crisp 0.35–0.5s entrances followed by comfortable reading holds, and restrained `#165DFF` accent reserved only for active actions and the brand glow.

## Format: landscape — 1920x1080 (30fps)
## Duration: 20s

## Visual identity (from `apps/desktop/src/styles/tokens.css`)
- Background: `#FFFFFF` (main canvas), `#F5F6F8` (sidebar / subtle surface)
- Border: `rgba(15, 23, 42, 0.08)` / `#E5E5EA`
- Text: `#0F172A` (primary), `#475569` (secondary), `#64748B` (muted)
- Accent: `#165DFF` (brand blue, hover `#1352E0`, ambient glow `rgba(22, 93, 255, 0.055)`)
- Status: `#22C55E` (verified success), `#EF4444` (real failure / `RETRY_BLOCKED`), `#F59E0B` (warning)
- Display / body font: `"Geist Variable", "Inter", "Segoe UI", system-ui, sans-serif`
- Code font: `"JetBrains Mono", "Cascadia Code", Consolas, monospace`
- Strongest visual element: Real KRYTH sunburst K emblem (`assets/brand/kryth-emblem-transparent.png`) + crisp light-mode workspace composer & compact tool rows.

## Share copy (draft)
Meet KRYTH: a Windows AI desktop workspace built with Tauri 2, React, and a local Python sidecar. It plans work, executes tools with compact status rows and `RETRY_BLOCKED` guardrails, integrates WebView2 on demand, and keeps every error honest.

## Audio direction
- Role: Warm, restrained bed with sparse, motion-matched UI accents
- Music: `happy-beats-business-moves-vol-12-by-ende-dot-app.mp3` (117.36s, steady & clean, ~109.96 BPM)
- Music treatment: Start at `0.0s`, volume `0.30`, smooth fade-in `0.4s`, gentle fade-out across `18.5s–20.0s`
- Music cue guidance: Bundled preset read (`assets/music/cues/happy-beats-business-moves-vol-12-by-ende-dot-app.music-cues.md`, 109.96 BPM).
  - Strong cue targets: `8.74s` (0.99, Scene 3 transition / tool execution reveal), `13.11s` (0.98, Scene 4 browser pane reveal), `17.47s` (0.99, Scene 5 outro emblem lockup).
  - Beat-grid windows: sequential tool rows aligned near `9.29s`, `9.83s`, `10.37s`, `10.93s` (with comfortable held visibility afterward).
- Audio-reactive treatment: subtle; ambient `rgba(22, 93, 255, 0.055)` radial glow breathing gently (no waveform/equalizer graphics).
- SFX posture: sparse, low/medium high-frequency risk picks from `sfx-analysis.md`:
  - `impact/impactSoft_medium_001.ogg` (low HF risk) on major scene reveals
  - `ui/click2.ogg` / `interface/click_003.ogg` (low HF risk) on composer send / toggle
  - `interface/drop_001.ogg` (soft placement) on tool row arrival
  - `impact/impactBell_heavy_000.ogg` (medium HF risk) on final logo landing
- Restraint rule: No bright/harsh high-frequency ticks on repeated text, no chaotic glitch sounds, no audio above `0.35` bed / `0.65` SFX.

## 9-Question Planning Rubric
1. **What is the app?** A Windows AI desktop workspace pairing a Tauri 2 + React light-mode shell with a local Python WebSocket sidecar, integrated WebView2 browser, and tool recovery layer.
2. **Most impressive claim?** Never shows a green checkmark on a broken call — compact tool rows, explicit `RETRY_BLOCKED` prevention, and Shadow-Git checkpoints keep agent work verifiable.
3. **Visual hook?** Minimal `#FFFFFF` frame with 5.5% `#165DFF` radial glow behind the real sunburst K emblem, expanding cleanly into the real workspace typography.
4. **Actual UI to show?** Splash lockup (`KrythSplashScreen.tsx`), Home composer (`What should we build?` from `KrythHomeScreen.tsx`), compact 30px tool rows + `RETRY_BLOCKED` row, context-aware right browser pane, and Windows x64 download/repo CTA.
5. **Shortest satisfying video?** 20 seconds (5 scenes × 3.0–4.4s).
6. **Tone?** `polished` — serious, minimal developer-tool launch film.
7. **Audio feel?** Clean steady instrumental bed (`vol-12`) + sparse warm clicks/soft impacts.
8. **Share caption?** Drafted above; canonical single caption saved in `share-copy.txt`.
9. **User flow worth showing?** Type task in `What should we build?` → watch compact tool execution + honest error/guardrail recovery → right browser pane opens on demand → verified outcome & lockup.

## Storyboard (Total = 20.0s)

### Scene 1 — Hook & Brand Reveal — 3.0s (`0.0s – 3.0s`)
Real sunburst K emblem centered over `#FFFFFF` with subtle `rgba(22,93,255,0.055)` radial glow. Wordmark `KRYTH` and tagline `Think. Build. Execute. Verify.` settle quickly and hold for clean reading.
- Sequential/interaction: emblem breathes in → wordmark & tagline slide up (`0.15s` stagger).
- Audio intent: clean atmospheric entry with warm soft reveal.
- Audio-coupled idea: soft `impactSoft_medium_001.ogg` on emblem settle (`0.3s`).
- Transition mood: soft fade → Scene 2 (`3.0s`).

### Scene 2 — The Workspace & Prompt — 5.74s (`3.0s – 8.74s`)
Minimal light-mode KRYTH shell frame (`#F5F6F8` rail + `#FFFFFF` main canvas). Exact copy from `KrythHomeScreen.tsx`: `What should we build?` and `Give KRYTH a task. It reads your workspace, plans the work and shows every step.` Task prompt types into the composer; the send button flips from neutral grey to `#165DFF` and fires.
- Sequential/interaction: simulated typing of a real developer prompt → send button turns `#165DFF` → click.
- Audio intent: quiet tactile workspace energy.
- Audio-coupled idea: subtle `click_003.ogg` on send press (`7.9s`).
- Transition mood: clean slide → Scene 3 (beat-locked: `8.74s`, strong cue `0.99`).

### Scene 3 — Compact Tool Execution & Honest Errors — 4.37s (`8.74s – 13.11s`)
Left-aligned execution timeline showing real KRYTH tool rows at compact height:
- `glob` — `apps/desktop/src/kryth/*.tsx` · Completed (green)
- `read` — `KrythSplashScreen.tsx` · Completed (green)
- `glob` — `.cryth/agent-test-temp` · `RETRY_BLOCKED` (red X — never green)
- Collapsible pill: `Retrying with a different approach` (Loop Breaker / Failure Learning collapsed by default)
- `edit` — `apps/desktop/src/kryth/KrythExecutionView.tsx` · Completed (green)
- Sequential/interaction: rows arrive along beat grid (`9.29s`, `9.83s`, `10.37s`, `10.93s`) and stay settled for comfortable reading until `13.11s`.
- Audio intent: precise, grounded engineering cadence.
- Audio-coupled idea: soft `drop_001.ogg` on first row and `RETRY_BLOCKED` row arrival.
- Transition mood: clean slide → Scene 4 (beat-locked: `13.11s`, strong cue `0.98`).

### Scene 4 — Context-Aware Browser & Stack — 4.36s (`13.11s – 17.47s`)
Split workspace: right-side WebView2 browser pane slides open automatically when the browser task starts (starts closed in plain chat), displaying clean tab chrome, subtle `#E5E6EB` resting divider, and active-task indicator pill (`Browser · Navigation completed`). Bottom metadata chips highlight real capabilities: `ConPTY Terminal`, `Shadow-Git Checkpoints`, `Skills & MCP`, `Local Python Sidecar`.
- Sequential/interaction: right pane glides open smoothly; capability pills reveal gently and hold.
- Audio intent: light, confident motion.
- Audio-coupled idea: `ui/click2.ogg` as right pane opens (`13.15s`).
- Transition mood: soft dip to `#FFFFFF` → Scene 5 (beat-locked: `17.47s`, strong cue `0.99`).

### Scene 5 — Outro & CTA — 2.53s (`17.47s – 20.0s`)
Return to pure `#FFFFFF` canvas with the sunburst K emblem, `KRYTH`, `Think. Build. Execute. Verify.`, and concise footer metadata: `Windows x64 · v0.1.0 · github.com/navadeep0508/Kryth`. Music gently fades out.
- Sequential/interaction: emblem & wordmark land together on strong cue `17.47s`; hold steady through `20.0s`.
- Audio intent: resonant, clean finish.
- Audio-coupled idea: `impactBell_heavy_000.ogg` at `0.55` volume on cue `17.47s`.

**Music mood for this video:** polished, clean, understated instrumental (`vol-12`).
**Audio summary:** A steady 110 BPM bed fades in cleanly under the emblem, stays low and supportive through workspace typing and compact tool rows, clicks softly into the browser reveal, and resolves with a single warm bell on the `17.47s` outro lockup.
