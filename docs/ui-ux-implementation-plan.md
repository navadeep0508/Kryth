# KRYTH Desktop — UI/UX Implementation Plan

## Status Legend
- `[x]` Completed
- `[/]` In Progress
- `[ ]` Pending

---

## Phase 1: Discovery & Audit
- [x] Inspect live app at `http://localhost:1420/` across all reachable routes, modals, and 5 desktop viewports (`1024×768` to `1920×1080`)
- [x] Archive before screenshots in artifact directory (`before_screenshots/`)
- [x] Document complete findings in `docs/ui-ux-audit.md`

## Phase 2: Design System & Plan
- [x] Define light-only neutral-first design system in `docs/design-system.md`
- [x] Create `docs/ui-ux-implementation-plan.md`

## Phase 3: Tokens & Core UI Primitives
- [x] Update `apps/desktop/src/styles/tokens.css` to exact KRYTH palette (`#FFFFFF`, `#F9FAFB`, `#F2F3F5`, `#E5E6EB`, `#111827`, `#454D5F`, `#6B7280`, `#165DFF`, `#0E4FD8`, `#EEF4FF`)
- [x] Refine `apps/desktop/src/app/index.css` (restrained browser-agent border, clean scrollbars, focus rings)
- [x] Standardize `apps/desktop/src/components/ui/button.tsx`, `badge.tsx`, `card.tsx`, `input.tsx`

## Phase 4: Main Agent Workspace & Composer
- [x] Fix `KrythComposer.tsx` width alignment (`max-w-[620px]` bug), neutralize decorative blue icons, tighten radii & controls
- [x] Refine `KrythHomeScreen.tsx` vertical balance, starter cards, and first-task banner
- [x] Refine `KrythExecutionView.tsx` for long-session readability and blue restraint

## Phase 5: Browser Panel & Right Contextual Panel
- [x] Refine `KrythRightPanel.tsx` and `KrythManagedBrowser.tsx` toolbar, URL bar, tabs, and crisp agent-control border

## Phase 6: Application Shell, Onboarding, Settings & Secondary Views
- [x] Fix `KrythApp.tsx` (`handleNewTask` disconnected error, Guided Tour vs Search overlay conflict, Search modal polish, aligned Plugins tablist, capture-phase `Ctrl+K`)
- [x] Refine `KrythNavRail.tsx` (clean footer status row, neutral-first active states, restrained radii)
- [x] Refine `KrythSplashScreen.tsx` & `KrythConnectionScreen.tsx` (remove radial blue glow, flatten checklist styling)
- [x] Refine `OnboardingShell.tsx`, `ProviderSetup.tsx`, `VerificationStep.tsx` (remove card-in-card nesting, fix scroll clipping)
- [x] Refine `KrythSettingsView.tsx` & `KrythManagementViews.tsx` (reduce pill clutter, fix Memory Refresh header wrap, fix `1024px` provider wrapping, remove blue icon overuse, deduplicate model ID subtitles)

## Phase 7: Visual Iteration & Verification
- [x] Visually inspect all redesigned screens & viewports (`1024×768` to `1920×1080`) via browser subagent and archive after screenshots (`after_screenshots/`)
- [x] Conduct independent principal-designer review & fix remaining polish issues
- [x] Run `npm run type-check` and `npm run build` in `apps/desktop/`
- [x] Deliver final verification report and quality scores
