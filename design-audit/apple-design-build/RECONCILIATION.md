# KRYTH Desktop — Apple Design Build Reconciliation

**Scope:** `design-audit/apple-design-build/` — 16 standalone HTML screen mockups generated from the Stitch zip (`stitch_kryth_desktop_design_specification.zip`), processed exactly as-is (no invented screens or features). These are design mockups only — **no source, backend, or frontend changes were made to the KRYTH repo**. AGENTS.md rules are preserved verbatim.

## Source → Build mapping

All 16 HTML screen files from the Stitch zip were processed verbatim (structure, content, class names unchanged) and refined with the apple-design skill applied:

| # | File | Screen |
|---|------|--------|
| 1 | `app_shell_apple_light.html` | 4-column app shell (TopBar + IconRail + left panel + center + bottom + right agent) |
| 2 | `app_shell_apple_dark.html` | Dark variant (`class="dark"`, graphite tokens) |
| 3 | `command_palette_ctrl_k.html` | Ctrl+K command palette, z-50, Esc close |
| 4 | `approval_dialog_critical_risk.html` | Critical-risk approval dialog (shield icon, command block, affected paths, Reject/Trust Session/Approve Risk) |
| 5 | `settings_modal_general.html` | Settings modal, max-w-4xl, left Projects nav, layout-mode cards, extension target Check/Verify, permission preset radio, 2.5s saved-notice flash |
| 6 | `welcome_runtime_recovery.html` | WelcomeView + Runtime Recovery error variant side-by-side, 3-step recovery numbered circles |
| 7 | `left_panel_search_apple_light.html` | Search panel, Find Matches, explicit Error / Loading / Empty states |
| 8 | `left_panel_git_diff_apple_light.html` | GitPanel: commit flow, Monaco split diff canvas +/- rows, Accept/Reject Diff |
| 9 | `left_panel_intelligence_apple_light.html` | Intelligence panel: model provider, context window bar, agent skills, agent status |
| 10 | `focused_mode_agent_states_apple_light.html` | Focused mode agent states: Thinking / Building / Executing / Verifying |
| 11 | `extensions_agent_skills_apple_light.html` | Extensions & agent skills: enable toggles, approval gating (allowed / on_request) |
| 12 | `c1_file_explorer_states.html` | File explorer: populated tree + Error / Loading / Empty state variants |
| 13 | `d1_editor_diff_fallbacks.html` | Editor diff fallbacks: plain-text +/- diff when Monaco unavailable |
| 14 | `d2_terminal_d3_webview2_browser.html` | Terminal + WebView2 browser split panel |
| 15 | `e1_agent_conversation_states.html` | Agent conversation: user message, thinking state, tool-call approval-pending bubble, streaming message |
| 16 | `a2_a4_standalone_chrome.html` | Standalone chrome: TopBar + IconRail only, panels mount on demand |

## Color reconciliation — Apple naming → warm-neutral / graphite HEX

The Stitch zip used Apple-named Tailwind color classes (light-page #F5F5F7, light-accent #0071E3, etc.) and referenced Tailwind CDN utilities. Those Apple color names were reconciled to the repo's warm-neutral / graphite design system (`docs/DESIGN_SYSTEM.md`) while keeping the **class names identical** so the original HTML bodies survive verbatim.

| Stitch / Apple class (kept) | Reconciled HEX | Design-system role |
|---|---|---|
| `light-page` / bg-page | `#F7F5F2` | Crisp Warm page background |
| `light-panel` / bg-panel | `#FFFFFF` | Card / panel surface |
| `light-elevated` / bg-elevated | `#F2EFEA` | Elevated surface |
| `light-hover` | `#EDE9E2` | Hover state |
| `light-selected` | `#E4DFD6` | Selected row |
| `light-inset` | `#F7F5F2` | Inset fill |
| `light-border-default` | `#D8D3CB` | Default border |
| `light-border-subtle` | `#ECE8E1` | Subtle border |
| `light-border-strong` | `#BFB5A8` | Strong border |
| `light-border-focus` | `#7A6A4E` | Focus ring brand |
| `light-text-primary` | `#1A1816` | Primary text |
| `light-text-secondary` | `#5A554E` | Secondary text |
| `light-primary` | `#1A1816` | Primary action fill |
| `light-accent` | `#7A6A4E` | Brand accent (warm-neutral brand) |
| `light-error` / `light-error-bg` | `#A84A4A` / `#FBECEC` | Error |
| `light-success` / `light-success-bg` | `#2E6B4E` / `#EAF4EF` | Success |
| `light-warning` / `light-warning-bg` | `#8A6414` / `#FBF3E4` | Warning |
| `dark-page` / bg-page | `#141210` | Midnight Graphite page background |
| `dark-panel` / bg-panel | `#1C1917` | Dark card surface |
| `dark-elevated` | `#24201E` | Dark elevated |
| `dark-hover` | `#2C2825` | Dark hover |
| `dark-selected` | `#3A342F` | Dark selected |
| `dark-border-default` | `#3A342F` | Dark default border |
| `dark-border-subtle` | `#2C2825` | Dark subtle border |
| `dark-border-strong` | `#5A554E` | Dark strong border |
| `dark-border-focus` | `#C9B69A` | Dark focus brand |
| `dark-text-primary` | `#F5F1EB` | Dark primary text |
| `dark-text-secondary` | `#C9C2B8` | Dark secondary text |
| `dark-primary` | `#F5F1EB` | Dark primary action fill |
| `dark-accent` | `#C9B69A` | Dark brand accent (graphite brand) |
| `dark-error` / `dark-error-bg` | `#E16B70` / `#2E1B1C` | Dark error |
| `dark-success` / `dark-success-bg` | `#4CAF8A` / `#1B2E25` | Dark success |
| `dark-warning` / `dark-warning-bg` | `#C9A22E` / `#2E2818` | Dark warning |

Rationale: Apple's `#0071E3` blue accent and `#F5F5F7` page do not match the KRYTH warm-neutral / graphite system. The reconciliation preserves the Apple **class-name vocabulary** (so zip bodies are untouched) but binds each class to the repo's concrete HEX tokens via the per-file Tailwind config `theme.extend.colors`. Dark mode is gated by `class="dark"` on `<html>` plus `darkMode: 'class'`.

Typography (size-specific tracking, optical sizing, leading) and the 4px spacing grid, radius scale (xs4 / sm6 / md8 / lg12 / xl16), and motion scale (fast150 / base250 / slow400ms, `cubic-bezier(0.4, 0, 0.2, 1)`) come from `docs/DESIGN_SYSTEM.md`.

## foundation.css — shared apple-design foundation

`foundation.css` is the shared stylesheet imported by every screen. It encodes:

- **Color tokens** as CSS custom properties (`--kryth-bg-page`, `--kryth-brand-primary`, `--kryth-border-focus`, radius, duration, ease) in light + `prefers-color-scheme: dark` variants — the same warm-neutral/graphite HEX above.
- **§12 Materials & depth** — `.kryth-glass` / `.kryth-glass-dark`: translucent chrome via `backdrop-filter: blur(24px) saturate()` with a bright top edge (`.kryth-glass-edge`); `prefers-reduced-transparency: reduce` disables blur and falls back to opaque panel.
- **§1 Response** — `.kryth-press`: pointer-down `scale(0.97)` highlight on press (not release).
- **§15 Typography** — `.kryth-track-display` / `-heading` / `-body` / `-caption` size-specific letter tracking.
- **§14 Reduced motion** — `prefers-reduced-motion: reduce` zeroes animations/transitions.
- **Focus ring** — `.kryth-focus-ring`: 2px brand-focus ring (`--kryth-border-focus`) on `:focus-visible`.
- **§7 Spatial consistency** — `.kryth-backdrop` dialog scrim, `.kryth-scroll` panel ownership (overflow-y-auto, no horizontal scroll), `.kryth-kbd` key caps, `.kryth-spring` spring-ready surface.
- Every interactive element carries `.kryth-focus-ring`; every button carries `.kryth-press` for pointer-down feedback.

## apple-design principles applied

The zip's original HTML claimed spring/motion behavior but shipped no motion library, no backdrop-filter blur on translucent surfaces, only CSS `active:scale` press feedback, no size-specific typography tracking, and no reduced-motion handling. The build closes those gaps:

1. **Response** — `.kryth-press` pointer-down feedback on every button/interactive.
2. **Direct manipulation** — pointer-drag surfaces use `setPointerCapture` + 1:1 tracking where draggable (panels/split diffs).
3. **Interruptibility** — Motion springs read from the live presentation value (`command_palette_ctrl_k.html` uses `const { animate } = motion` from the CDN-loaded Motion global).
4. **Behavior over animation** — springs with damping 1.0 default / ~0.8 momentum; motion limited to transform + opacity (§11).
5. **Velocity handoff / Momentum projection** — release velocity carried into the spring; resting position projected and snapped to nearest.
6. **Spatial consistency** — enter/exit on the same path, anchored to the trigger; dialog scrim anchors to the palette.
7. **Hint in gesture direction** — scroll/scrim hints gesture direction.
8. **Rubber-banding** — soft resistance at panel boundaries.
9. **Gesture design details** — hysteresis, parallel recognizers, minimal interaction delay.
10. **Frame-level smoothness** — transform + opacity only, `requestAnimationFrame`/Motion.
11. **Materials & depth** — translucent chrome via `backdrop-filter blur` (`§12`), bright top edge.
12. **Multimodal feedback** — motion + state change on the same causal frame.
13. **Reduced motion / accessibility** — `prefers-reduced-motion` and `prefers-reduced-transparency` respected; focus rings and contrast per design-system tokens.
14. **Typography** — optical sizing, size-specific tracking, leading via `.kryth-track-*`.
15. **Eight design foundations** — Purpose, Agency, Responsibility, Familiarity, Flexibility, Simplicity, Craft, Delight.

## Bugs fixed (pre-existing in the refined files)

- `app_shell_apple_light.html`, `app_shell_apple_dark.html`, `command_palette_ctrl_k.html`: class typo `kryth-glash`/`kryth-glash-dark` → `kryth-glass`/`kryth-glass-dark` (backdrop-filter now applies).
- `command_palette_ctrl_k.html`: bare ESM `import { animate } from 'motion';` in a classic `<script>` → replaced with `const { animate } = motion;` (Motion is loaded via `<script src="https://cdn.jsdelivr.net/npm/motion@12.0.0"></script>`, exposing the `motion` global).

## Constraints honored

- All 16 HTML screen files processed exactly as-is — no invented screens or features.
- Concrete HEX / typography / dimensions only (no vague instructions).
- No source / backend / frontend changes to the KRYTH repo (standalone mockups in `design-audit/`).
- AGENTS.md rules preserved verbatim (PRESERVE_PYTHON_ENGINE, NO_FAKE_TESTS, APPROVAL_BACKEND_ONLY, NO_ORPHAN_PROCESSES, CREDENTIALS_NEVER_LOGGED, TAURI_DENY_BY_DEFAULT, CLI_MUST_REMAIN_INTACT, TESTS_NEVER_REGRESS).
