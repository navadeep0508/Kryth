# Hyperframes Composition Brief: KRYTH

## Objective
Create a 20-second polished launch-style brag video for KRYTH, grounded in its actual Windows desktop UI tokens, brand assets, and real product copy.

## Output
- Composition directory: `brag-output/composition/`
- Target rendered video: `brag-output/brag.mp4` (blocked locally until FFmpeg + FFprobe are installed on PATH — see render note below)
- Format: landscape — `1920x1080` at `30fps`
- Duration: `20s`

## Source Material
- Project root: `C:\Users\navadeep\Documents\projects\kryth`
- Primary files read:
  - `README.md`
  - `apps/desktop/src/styles/tokens.css`
  - `apps/desktop/src/kryth/KrythSplashScreen.tsx`
  - `apps/desktop/src/kryth/KrythHomeScreen.tsx`
  - `apps/desktop/src-tauri/tauri.conf.json`
- Brand assets: `assets/brand/kryth-emblem-transparent.png` (copied into `composition/assets/brand/`)
- Product name: `KRYTH`
- Tagline / strongest claim: `Think. Build. Execute. Verify.`
- Key UI / visual moment to recreate:
  - Splash emblem lockup with 5.5% `#165DFF` radial glow
  - Home screen prompt composer (`What should we build?`)
  - Compact 30px tool execution rows with real `RETRY_BLOCKED` error state + collapsed Loop Breaker pill
  - Context-aware right WebView2 browser pane sliding open on demand
- Copy that must appear verbatim:
  - `KRYTH`
  - `Think. Build. Execute. Verify.`
  - `What should we build?`
  - `Give KRYTH a task. It reads your workspace, plans the work and shows every step.`
  - `RETRY_BLOCKED`
  - `v0.1.0`

## Creative Direction
- Tone preset: `polished`
- Creative direction: Minimal light-mode developer desktop launch film
- Interpretation: Calm precision, generous `#FFFFFF` canvas, restrained `#165DFF` accent, sharp transitions followed by legible settled holds.
- Angle: Show KRYTH's real workflow and trust guardrails — honest failures, duplicate-call prevention, compact rows, and on-demand browser integration — instead of vague AI hype.
- Hook: Real sunburst K emblem + subtle `#165DFF` ambient glow → wordmark & tagline.
- Outro / punchline: Clean emblem lockup with `Windows x64 · v0.1.0 · github.com/navadeep0508/Kryth`.
- Avoid:
  - Generic SaaS language ("streamline your workflow", "10x faster")
  - Dark mode (KRYTH is light-mode only)
  - Fake screenshots, fake terminal dumps, or fabricated metrics
  - Heavy neon gradients or glowing borders at rest

## Visual Identity
- Background: `#FFFFFF` (main canvas), `#F5F6F8` (sidebar / subtle surface)
- Border: `rgba(15, 23, 42, 0.08)` / `#E5E5EA`
- Text: `#0F172A` (primary), `#475569` (secondary), `#64748B` (muted)
- Accent: `#165DFF` (`rgba(22, 93, 255, 0.055)` ambient glow)
- Status: `#22C55E` (success), `#EF4444` (error / `RETRY_BLOCKED`), `#F59E0B` (warning)
- Display / body font: `"Geist Variable", "Inter", "Segoe UI", system-ui, sans-serif`
- Code font: `"JetBrains Mono", "Cascadia Code", Consolas, monospace`

## Storyboard Summary (20.0s)
1. **Hook & Brand Reveal** (`0.0s – 3.0s`) — Sunburst K emblem, `KRYTH`, `Think. Build. Execute. Verify.`
2. **Workspace & Prompt** (`3.0s – 8.74s`) — Real `What should we build?` home composer with typing + send button turning `#165DFF`
3. **Compact Tool Execution & Guardrails** (`8.74s – 13.11s`) — 30px tool rows + honest red `RETRY_BLOCKED` + collapsed retry pill (beat-locked at `8.74s`)
4. **Context-Aware Browser & Stack** (`13.11s – 17.47s`) — Right WebView2 browser pane slides open cleanly alongside capability chips (beat-locked at `13.11s`)
5. **Outro Lockup** (`17.47s – 20.0s`) — Clean emblem + `KRYTH` + tagline + `Windows x64 · v0.1.0 · github.com/navadeep0508/Kryth` (beat-locked at `17.47s`)

## Audio
- Music: `assets/music/happy-beats-business-moves-vol-12-by-ende-dot-app.mp3` (track-index 10, volume `0.30`)
- Cue preset: `.agents/skills/brag/assets/music/cues/happy-beats-business-moves-vol-12-by-ende-dot-app.music-cues.json` (`109.96 BPM`)
- Strong cue locks: `8.74s` (Scene 3), `13.11s` (Scene 4), `17.47s` (Scene 5)
- Beat-grid window: `9.29s`, `9.83s`, `10.37s`, `10.93s` (tool row reveals)
- Selected SFX (low/medium HF risk per `sfx-analysis.md`):
  - `assets/sfx/impact/impactSoft_medium_001.ogg` (`0.25s`, volume `0.55`, track 11)
  - `assets/sfx/interface/click_003.ogg` (`7.90s`, volume `0.55`, track 12)
  - `assets/sfx/interface/drop_001.ogg` (`9.25s`, volume `0.45`, track 13)
  - `assets/sfx/interface/drop_001.ogg` (`10.35s`, volume `0.45`, track 14)
  - `assets/sfx/ui/click2.ogg` (`13.15s`, volume `0.50`, track 15)
  - `assets/sfx/impact/impactBell_heavy_000.ogg` (`17.47s`, volume `0.55`, track 16)
- Audio-reactive treatment: skipped for initial local bundle (requires FFmpeg/librosa extraction pipeline; subtle CSS breathing animation used instead).

## Local Render Status
- **Rendered & verified** (`hyperframes v0.10.61` + `C:\ffmpeg\bin\ffmpeg.exe`):
  - `hyperframes check`: **0 errors**, **54/54 text checks pass WCAG AA**, 0 layout/motion/audio issues.
  - `brag-output/brag.mp4`: `1920×1080`, `30fps`, `600` frames, `20.000s`, H.264 (`yuv420p`) + 48kHz stereo AAC (`1,268,973` bytes), poster baked as frame 0.
  - `brag-output/brag.jpg`: settled closing-lockup poster frame (`42,132` bytes).
  - Re-render anytime with `.\docs\demos\render-brag.ps1`.
