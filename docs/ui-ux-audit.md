# KRYTH Desktop — UI/UX Audit

**Target:** `apps/desktop/src/` & running application at `http://localhost:1420/`  
**Viewports audited:** `1024×768`, `1280×800`, `1366×768`, `1440×900`, `1920×1080`  
**Mode:** Light-only desktop application (`#FFFFFF` canvas, `#F9FAFB` sidebar, `#165DFF` restrained accent)

---

## 1. Discovered Screens & Components

1. **Application Shell & Navigation (`KrythApp.tsx`, `KrythNavRail.tsx`, `KrythPanelDivider.tsx`)**
   - Left resizable/collapsible navigation rail (`240px` expanded / `56px` collapsed), main content pane, global Search / Command Palette (`Ctrl+K`), `KrythModals` (Plan Review), `KrythGuidedTour` (`1/6` spotlight overlay).
2. **Startup & Runtime Gate (`KrythSplashScreen.tsx`, `KrythConnectionScreen.tsx`)**
   - Branded splash screen (`KrythLogoAnimation`, `StartupStatus`, slow-startup retry, expandable error details).
   - Runtime connection gate (`Unable to connect to KRYTH Runtime`, 6-item connection checklist, error alert, diagnostics JSON drawer, troubleshooting drawer).
3. **Onboarding Flow (`OnboardingShell.tsx`, `WelcomeStep.tsx`, `WorkspaceStep.tsx`, `ProviderStep.tsx`, `ProviderSetup.tsx`, `PreferencesStep.tsx`, `VerificationStep.tsx`)**
   - 5-step modal-card wizard: Welcome → Workspace → Connect AI Provider → Preferences → Environment Verification.
4. **Home / New Task (`KrythHomeScreen.tsx`, `KrythComposer.tsx`)**
   - Hero (`KRYTH workspace` / `What should we build?`), dismissible first-task card, hero `KrythComposer`, 2×2 starter prompt grid.
5. **Main Agent Workspace (`KrythExecutionView.tsx`, `KrythMarkdown.tsx`, `KrythToolCard.tsx`, `thinking-loader-clean.tsx`, `message-actions-clean.tsx`, `tool-call-card-clean.tsx`)**
   - Conversation thread, user/assistant message presentation, grouped tool execution steps, thinking/reasoning indicator, session `KrythComposer`, and resizable `KrythRightPanel`.
6. **Right Contextual Panel & Managed Browser (`KrythRightPanel.tsx`, `KrythManagedBrowser.tsx`)**
   - Tabbed side panel (`browser`, `file`, `artifact`, `tasks`), WebView2 browser toolbar, URL bar, tab strip, element picker ("Ask KRYTH"), agent-control viewport indicator.
7. **Management & Secondary Views (`KrythSettingsView.tsx`, `KrythManagementViews.tsx`)**
   - **Settings**: General, Models & Keys, Agent, Advanced.
   - **Skills & Plugins**: Skills tab + MCP Servers tab.
   - **Memory & Checkpoints**: Memory entries + session checkpoints.
   - **Automations**: Placeholder empty state (`Not implemented`).
8. **Shared UI Primitives (`components/ui/button.tsx`, `badge.tsx`, `card.tsx`, `input.tsx`, `dialog.tsx`, `empty-state-clean.tsx`, `styles/tokens.css`, `app/index.css`)**

---

## 2. Prioritized Issues

### P0 — Critical Functionality & Usability Issues

1. **`KrythApp.tsx` (`handleNewTask`) — Uncaught promise & stuck view when bridge is disconnected**
   - **Exact problem:** Clicking **New Task** in `KrythNavRail` calls `await startNewSession()` before `setView("guid")`. When `kryth-bridge` is not connected, `startNewSession()` rejects with `Error: Cannot send 'clear_session': kryth-bridge is not connected`, leaving the **New Task** button highlighted while the main pane remains stuck on Settings or another view.
   - **Why it harms the experience:** Navigation breaks silently and leaves the sidebar active state out of sync with the visible screen.
   - **Recommended correction:** Catch/handle `startNewSession()` errors gracefully so `setView("guid")` still completes (or surfaces a non-blocking notice), and never leave navigation state desynchronized.
   - **Priority:** P0

2. **`KrythApp.tsx` / `KrythGuidedTour.tsx` — Z-index & overlay collision between Search Modal and Guided Tour**
   - **Exact problem:** Opening Search (`Ctrl+K`) while `KrythGuidedTour` is active renders both overlays simultaneously (`z-50` vs `z-[70]`), causing the tour spotlight to dim half of the Search modal.
   - **Why it harms the experience:** Both overlays become visually broken and confusing to dismiss.
   - **Recommended correction:** Suppress `KrythGuidedTour` while `searchOpen` (or any modal) is open, and ensure overlay layering follows a strict z-index scale.
   - **Priority:** P0

---

### P1 — Major Visual & UX Problems

3. **`KrythHomeScreen.tsx` & `KrythComposer.tsx` — Composer right-edge misalignment (20px step-in)**
   - **Exact problem:** `KrythHomeScreen` wraps the first-task banner, composer, and 2×2 starter grid in `max-w-[640px]`, but `KrythComposer.tsx:432` applies `variant === "hero" && "max-w-[620px]"`. This makes the composer 20px narrower on the right edge than the elements directly above and below it at all 5 tested viewports.
   - **Why it harms the experience:** Creates an obvious, sloppy alignment break on the primary landing screen.
   - **Recommended correction:** Remove the `max-w-[620px]` cap in `KrythComposer` (let the parent container own the `max-w-[640px]` width) so all three blocks share an exact left/right edge.
   - **Priority:** P1

4. **`KrythHomeScreen.tsx` — Excessive vertical void at `1440×900` and `1920×1080`**
   - **Exact problem:** The hero container uses `flex-1 items-center justify-center`, pushing the composer stack to the bottom of the viewport and creating a ~260px empty white gap in the middle of the screen at `1920×1080`.
   - **Why it harms the experience:** Makes the workspace feel disconnected and stretched vertically on standard desktop monitors.
   - **Recommended correction:** Center the entire home stack (hero + composer + suggestions) as a cohesive vertical group with balanced spacing (`gap-6`/`gap-7`) and comfortable top/bottom breathing room.
   - **Priority:** P1

5. **`tokens.css`, `KrythSettingsView.tsx`, `KrythManagementViews.tsx`, `VerificationStep.tsx`, `KrythComposer.tsx` — Excessive blue usage & inconsistent color palette**
   - **Exact problem:** `--bg-sidebar` (`#F5F6F8`), `--text-primary` (`#0F172A`), `--border-default` (`rgba(15, 23, 42, 0.08)`) deviate from the target KRYTH palette (`#F9FAFB`, `#111827`, `#E5E6EB`, `#454D5F`, `#6B7280`). Meanwhile `#165DFF` / `--kryth-brand-link` is overused on section icons (`KeyRound`, `Server`, `Wrench`, `Sparkles`, `Globe`, `BookOpen`, `Plug`), ordinary badges, active pills, and decorative glows (`KrythSplashScreen` radial gradient, `.kryth-browser-agent-glow` heavy inset bloom).
   - **Why it harms the experience:** Reads like a generic AI template with blue everywhere instead of a calm, neutral-first professional desktop tool where blue signals only primary actions, focus, and meaningful active/progress states.
   - **Recommended correction:** Align `tokens.css` to the exact KRYTH light palette (`#FFFFFF`, `#F9FAFB`, `#F2F3F5`, `#E5E6EB`, `#111827`, `#454D5F`, `#6B7280`, `#165DFF`, `#0E4FD8`, `#EEF4FF`) and strip blue from decorative icons, ordinary pills, and ambient glows.
   - **Priority:** P1

6. **`components/ui/button.tsx` & cross-app controls — Excessive pill rounding (`rounded-4xl` / `rounded-full`) & inconsistent button styles**
   - **Exact problem:** `button.tsx` defaults to `rounded-4xl` and `lg: rounded-full` with `before:` pseudo-element shadows, while views mix `rounded-full` pills, `rounded-lg` buttons, thick dark-bordered pills, and inconsistent heights/paddings.
   - **Why it harms the experience:** Creates visual noise and makes interactive hierarchy unclear (especially in Settings → Models & Keys where 8+ pills compete in one viewport).
   - **Recommended correction:** Standardize `Button` to intentional desktop radii (`rounded-[6px]` / `rounded-[8px]`), flat hairline borders, and clean Primary / Secondary / Ghost / Destructive variants; reserve `rounded-full` strictly for compact status dots or send/stop icon controls where appropriate.
   - **Priority:** P1

7. **`OnboardingShell.tsx`, `VerificationStep.tsx`, `ProviderSetup.tsx`, `KrythSettingsView.tsx` — Card-in-card nesting**
   - **Exact problem:** Onboarding Step 3 nests a bordered provider details card inside the outer wizard card; Step 5 nests 8 individual bordered cards inside the wizard card; Settings → Models & Keys nests bordered `Connection & key` and `Models` cards plus highlighted row cards.
   - **Why it harms the experience:** Heavy visual boxing adds clutter and reduces scannability.
   - **Recommended correction:** Replace nested cards with clean hairline dividers (`divide-y`), whitespace, and flat list rows.
   - **Priority:** P1

---

### P2 — Consistency & Refinement

8. **`KrythManagementViews.tsx` (Memory & Checkpoints) — Header Refresh button wraps below subtitle**
   - **Exact problem:** The Refresh button wraps onto a second line underneath the subtitle instead of sitting right-aligned in the header row.
   - **Why it harms the experience:** Breaks header alignment consistency across management views.
   - **Recommended correction:** Use `flex items-start justify-between gap-4` with `shrink-0` on the action button.
   - **Priority:** P2

9. **`KrythSettingsView.tsx` (Models & Keys) — Narrow-width pill wrapping & <1024px stacking**
   - **Exact problem:** At `1024×768`, `"Not connected"` wraps under `NVIDIA NIM` in the `236px` provider list; below `1024px`, the provider list stacks above the detail pane, pushing Models offscreen.
   - **Why it harms the experience:** Cramped layout on smaller desktop windows.
   - **Recommended correction:** Keep provider rows single-line with a compact status dot + concise label, and adjust grid/flex proportions so both panes remain usable at `1024×768`.
   - **Priority:** P2

10. **`KrythNavRail.tsx` — Bottom connection pill & active styling**
    - **Exact problem:** Bottom connection indicator is a full-width `rounded-full` pill card; active sidebar items use blue text (`text-[var(--kryth-brand-link)]`) on blue-tinted pill.
    - **Why it harms the experience:** Feels like a web template rather than a native desktop sidebar.
    - **Recommended correction:** Use a clean, understated footer status row (8px status dot + crisp label + inline retry link) and neutral-first active nav state (`#EEF4FF` or `#F2F3F5` with `#111827` primary text and restrained `#165DFF` indicator).
    - **Priority:** P2

11. **`KrythManagedBrowser.tsx` & `KrythRightPanel.tsx` — Browser chrome integration & agent glow**
    - **Exact problem:** Browser toolbar and empty/error states have slightly different button heights/radii from the rest of the workspace, and `.kryth-browser-agent-glow::after` casts a 24px blue inner blur glow.
    - **Why it harms the experience:** Makes the browser feel like a separate widget and introduces a "glow" AI-slop tell.
    - **Recommended correction:** Unify toolbar height (`h-10`), `rounded-[6px]` icon buttons, crisp `1px` `#E5E6EB` hairlines, and replace the 24px blur glow with a clean, crisp `1.5px` `#165DFF` inset border + compact status pill when the agent controls the page.
    - **Priority:** P2

12. **`KrythExecutionView.tsx` — Conversation density & tool-card restraint**
    - **Exact problem:** Some tool cards, error banners, and empty states use extra borders/shadows or blue icons where neutral hierarchy is cleaner.
    - **Why it harms the experience:** Long coding sessions become visually noisy.
    - **Recommended correction:** Refine message spacing, keep user/assistant distinction crisp without heavy boxes, use neutral-first tool rows with semantic status dots only.
    - **Priority:** P2

---

### P3 — Minor Polish

13. **`KrythSplashScreen.tsx` — Ambient radial blue glow**
    - **Exact problem:** Line 52–59 renders a radial blue gradient (`rgba(22,93,255,0.055)`) behind the logo.
    - **Recommended correction:** Remove decorative gradient glow; rely on clean `#FFFFFF` canvas, crisp emblem, typography, and smooth status indicator.
    - **Priority:** P3

14. **`ProviderSetup.tsx` — Scroll container bottom clipping**
    - **Exact problem:** `LM Studio` at the bottom of the 2-column provider grid is partially clipped at the bottom edge of the scroll container.
    - **Recommended correction:** Add bottom padding (`pb-2`) or adjust `max-h` cleanly so rows don't clip mid-pill.
    - **Priority:** P3

15. **Disabled button & placeholder contrast**
    - **Exact problem:** Disabled primary buttons and muted labels in some forms have low contrast.
    - **Recommended correction:** Ensure `--text-muted` (`#6B7280`) and `--text-secondary` (`#454D5F`) are used consistently for readable hierarchy.
    - **Priority:** P3
