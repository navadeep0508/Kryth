# KRYTH Dark Design System Mapping

## 1. Purpose
This document records the current dark UI token decisions and the components that still use hardcoded light surfaces. The goal is a single semantic token layer with no component-specific dark color forks.

## 2. Starting palette
- Application background: `#0B0B0D`
- Main workspace: `#111113`
- Primary surface: `#17171A`
- Elevated surface: `#1D1D21`
- Secondary surface: `#232328`
- Hover surface: `#292930`
- Active surface: `#303039`
- Primary text: `#F5F5F7`
- Secondary text: `#B4B4BE`
- Muted text: `#858591`
- Disabled text: `#60606B`
- Inverse text: `#111113`
- Subtle border: `#26262C`
- Default border: `#32323A`
- Strong border: `#41414C`
- Focus border: `#0A84FF`
- Primary blue: `#0A84FF`
- Hover blue: `#3395FF`
- Pressed blue: `#0066CC`
- Soft blue background: `#10243A`
- Blue border: `#174B78`
- Success: `#30D158`
- Warning: `#FFB340`
- Error: `#FF453A`
- Information: `#64B5F6`

These are starting tokens. Adjust only for readability and hierarchy.

## 3. Semantic tokens
- `--background`
- `--foreground`
- `--surface`
- `--surface-secondary`
- `--surface-elevated`
- `--surface-hover`
- `--surface-active`
- `--border`
- `--border-strong`
- `--border-focus`
- `--text-primary`
- `--text-secondary`
- `--text-muted`
- `--text-disabled`
- `--accent`
- `--accent-hover`
- `--accent-pressed`
- `--accent-soft`
- `--success`
- `--warning`
- `--danger`
- `--info`
- `--focus-ring`

## 4. Current gaps
The current codebase keeps a light-first token layer and several components hardcode light surfaces in dark mode, especially:

- `apps/desktop/src/styles/tokens.css`
- `apps/desktop/src/kryth/KrythComposer.tsx`
- `apps/desktop/src/kryth/KrythApp.tsx`
- `apps/desktop/src/kryth/KrythExecutionView.tsx`
- `apps/desktop/src/kryth/KrythManagementViews.tsx`
- `apps/desktop/src/kryth/KrythRightPanel.tsx`
- `apps/desktop/src/kryth/KrythModals.tsx`
- `apps/desktop/src/kryth/KrythNavRail.tsx`
- `apps/desktop/src/kryth/KrythTerminalView.tsx`

## 5. Plan
1. Add dark surface tokens to `tokens.css`.
2. Replace hardcoded light surfaces in the composer first, then shell, then management views and panels.
3. Keep browser frame and webpage rendering unchanged.
4. Verify with type-check, tests, build, and live screenshots.

## 6. References
- Phase 4 request in the project instructions.
- Existing files under `apps/desktop/src/styles/` and `apps/desktop/src/kryth/`.
