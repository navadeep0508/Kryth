# KRYTH Desktop UI/UX Improvements (Light Mode Only)

1. **Standardized Light-Mode-Only System** (`src/app/theme.ts`, `public/theme-init.js`, `index.html`, `src/styles/tokens.css`, `src/kryth/KrythMarkdown.tsx`, `src/kryth/KrythTerminalView.tsx`, `src/components/ui/tool-call-card-clean.tsx`).
2. **Shared Switch Primitive** (`src/components/ui/switch.tsx`) updated to exact `36×20px` track, `16px` white circle thumb, `#E5E6EB` off / `#165DFF` on, 150ms transition, zero `dark:` classes.
3. **Home / New Task** (`src/kryth/KrythHomeScreen.tsx`): removed duplicate floating workspace chip above composer and tightened vertical spacing.
4. **Search Modal** (`src/kryth/KrythApp.tsx`): stripped Windows `\\?\` extended-length path prefixes for display only while preserving internal paths; bolded result titles.
5. **Management Breadcrumb** (`src/kryth/KrythApp.tsx`): replaced `Active task > Current task > Memory & Checkpoints` with a concise page label and right-aligned link back to the active task.
6. **Settings — General** (`src/kryth/KrythSettingsView.tsx`): added Secondary `Change` button on Current workspace wired to `pickProjectFolder` + `setWorkspaceCwd`, and stripped `\\?\` for display.
7. **Splash & Onboarding** (`KrythSplashScreen.tsx`, `StartupStatus.tsx`, `OnboardingShell.tsx`, `OnboardingProgress.tsx`): `2px` progress rail, `~5%` ambient glow, `6s` slow-startup retry pill, collapsible error disclosure, `v0.1.0` pill, centered `max-w-[560px]` card, `Enter`/`Esc` keyboard navigation.
8. **Tool Execution, Sidebar, Browser & Composer** (`KrythExecutionView.tsx`, `krythStore.ts`, `KrythNavRail.tsx`, `KrythManagedBrowser.tsx`, `KrythComposer.tsx`): compact `30px` rows, accurate error/blocked/timeout icons and red tint, collapsible Markdown pills for internal Loop Breaker / Failure Learning notices, deduplicated sidebar active task & softened `New Task`, glow only while browser actively runs, widened model picker (`max-w-[260px]`), and neutral-to-blue send button.
