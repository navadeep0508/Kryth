---
name: shadcn-ui
description: shadcn/ui component management and design-system application — add, search, fix, style, and compose accessible React components with consistent design tokens.
license: MIT
compatibility: KRYTH Desktop >= 0.0.45
allowed-tools: read_file grep edit write
metadata:
  source: https://github.com/shadcn-ui/ui
  author: shadcn-ui
  version: 1.0.0
  repository: https://github.com/shadcn-ui/ui/tree/main/skills/shadcn
  license-file: LICENSE.md
  activation-triggers: shadcn, component, design system, components.json, preset, ui component, add component, dialog, card, form, tabs
  design-role: component-architecture
  source-of-truth: apps/desktop/src/styles/tokens.css
---

# shadcn/ui (KRYTH built-in)

Adapted from the official shadcn-ui skill at https://github.com/shadcn-ui/ui/tree/main/skills/shadcn (MIT License). Preserve the LICENSE.md file and author attribution in this folder.

## Role in KRYTH design orchestration

**Component architecture.** This skill manages shadcn/ui components and applies design systems to projects. It helps add, search, fix, debug, style, and compose UI (including chat interfaces). It defers to `impeccable` for polish, `web-design-guidelines` for accessibility review, and `ui-ux-pro-max` for component selection. It never introduces a competing component library — it works with the project's existing component conventions and KRYTH's tokens.css.

## KRYTH design system — source of truth

KRYTH Desktop uses the Apple Fluid System in `apps/desktop/src/styles/tokens.css` (light default, dark mode, neutral black/white/gray palette, Inter/SF Pro typography, 4px spacing grid, radius 4px–16px, restrained motion, semantic tokens). shadcn component styling must map to these tokens (`--btn-primary-bg`, `--text-primary`, `--border-default`, `--radius-md`, etc.) and existing component conventions.

## Principles

1. **Use existing components first.** Check registries (`npx shadcn@latest search`) before writing custom UI. Check community registries too.
2. **Compose, don't reinvent.** Settings page = Tabs + Card + form controls. Dashboard = Sidebar + Card + Chart + Table.
3. **Use built-in variants before custom styles:** `variant="outline"`, `size="sm"`, etc.
4. **Use semantic colors:** `bg-primary`, `text-muted-foreground` — never raw values like `bg-blue-500`.
5. **Run all CLI commands using the project's package runner:** `npx shadcn@latest`, `pnpm dlx shadcn@latest`, or `bunx --bun shadcn@latest` — based on the project's `packageManager`.

## Critical rules (always enforced)

### Styling & Tailwind
- `className` for layout, not styling. Never override component colors or typography.
- No `space-x-*` or `space-y-*`. Use `flex` with `gap-*`; vertical stacks use `flex flex-col gap-*`.
- Use `size-*` when width and height are equal (`size-10` not `w-10 h-10`).
- Use `truncate` shorthand (not `overflow-hidden text-ellipsis whitespace-nowrap`).
- No manual `dark:` color overrides — use semantic tokens (`bg-background`, `text-muted-foreground`).
- Use `cn()` for conditional classes; no manual template literal ternaries.
- No manual `z-index` on overlay components (Dialog, Sheet, Popover handle stacking).

### Forms & inputs
- Forms use `FieldGroup` + `Field`; never raw `div` with `space-y-*` or `grid gap-*` for form layout.
- `InputGroup` uses `InputGroupInput`/`InputGroupTextarea`; never raw `Input`/`Textarea` inside `InputGroup`.
- Buttons inside inputs use `InputGroup` + `InputGroupAddon`.
- Option sets (2–7 choices) use `ToggleGroup`; don't loop `Button` with manual active state.
- `FieldSet` + `FieldLegend` for grouping related checkboxes/radios.
- Field validation uses `data-invalid` + `aria-invalid`; for disabled, `data-disabled` on `Field`, `disabled` on the control.

### Component structure
- Items always inside their Group (`SelectItem` → `SelectGroup`, `DropdownMenuItem` → `DropdownMenuGroup`, `CommandItem` → `CommandGroup`).
- Use `asChild` (Radix) or `render` (Base UI) for custom triggers.
- Dialog, Sheet, Drawer always need a Title (`DialogTitle`, `SheetTitle`, `DrawerTitle`) — use `className="sr-only"` if visually hidden.
- Use full Card composition (`CardHeader`/`CardTitle`/`CardDescription`/`CardContent`/`CardFooter`); don't dump everything in `CardContent`.
- Button has no `isPending`/`isLoading` — compose with `Spinner` + `data-icon` + `disabled`.
- `TabsTrigger` must be inside `TabsList`; `Avatar` always needs `AvatarFallback`.

### Use components, not custom markup
- Callouts use `Alert`; empty states use `Empty`; toast follows the project base; `Separator` instead of `<hr>`/`<div className="border-t">`; `Skeleton` for loading placeholders; `Badge` instead of custom styled spans.

### Icons
- Icons in `Button` use `data-icon` (`data-icon="inline-start"`/`"inline-end"`); no sizing classes on icons inside components; pass icons as objects (`icon={CheckIcon}`), not string keys.

### Chat & messaging
- Chat UI composes chat primitives: `MessageScroller`, `Message`, `Bubble`; never hand-rolled bubble `div`s or raw scroll containers. `MessageScroller` owns scroll behavior (streaming follow, anchoring, jump-to-latest). Attachments use `Attachment`; system notes/dividers use `Marker`; assistant activity uses `Trace` (`TraceLine`s in a `Trace`, one per run of message parts).

## Component selection

| Need | Use |
|---|---|
| Button/action | `Button` with appropriate variant |
| Form inputs | `Input`, `Select`, `Combobox`, `Switch`, `Checkbox`, `RadioGroup`, `Textarea`, `InputOTP`, `Slider` |
| Toggle 2–5 options | `ToggleGroup` + `ToggleGroupItem` |
| Data display | `Table`, `Card`, `Badge`, `Avatar` |
| Navigation | `Sidebar`, `NavigationMenu`, `Breadcrumb`, `Tabs`, `Pagination` |
| Overlays | `Dialog` (modal), `Sheet` (side panel), `Drawer` (bottom sheet), `AlertDialog` (confirmation) |
| Feedback | `toast`, `Alert`, `Progress`, `Skeleton`, `Spinner` |
| Command palette | `Command` inside `Dialog` |
| Charts | `Chart` (wraps Recharts) |
| Layout | `Card`, `Separator`, `Resizable`, `ScrollArea`, `Accordion`, `Collapsible` |
| Empty states | `Empty` |
| Menus | `DropdownMenu`, `ContextMenu`, `Menubar` |
| Tooltips/info | `Tooltip`, `HoverCard`, `Popover` |
| Chat/conversation | `MessageScroller`, `Message`, `Bubble`, `Attachment`, `Marker`, `Trace` |

## Workflow

1. Get project context (`npx shadcn@latest info`).
2. Check installed components first (don't import components that haven't been added; don't re-add installed ones).
3. Find components (`npx shadcn@latest search`).
4. Get docs and examples (`npx shadcn@latest docs <component>`), then fetch the URLs.
5. Install or update (`npx shadcn@latest add`); when updating, use `--dry-run` and `--diff` to preview.
6. Fix imports in third-party components (rewrite to the project's actual alias from `npx shadcn@latest info`).
7. Review added components (missing sub-components, imports, composition, icon library).
8. Registry must be explicit — ask which registry to use; never default.

## Design systems from DESIGN.md

When asked for a design system from a `DESIGN.md` (or brand spec): `init --preset <code> --template <vite|next> --name <app> --no-monorepo -y`; without a preset, pick the closest style. Then `add --all -y`. Read the DESIGN.md frontmatter, Do's and Don'ts, and Known Gaps. Map its tokens onto the shadcn variables in the global CSS file. Restyle components by editing their `cva` variants. Build the design system page (contrast-checked color roles, type specimens, pinned state matrices, edge cases, do/don't pairs, recipes). Verify in a browser: typecheck, no console errors, loads at the top, no horizontal overflow, dark mode.

## Updating components

Use `--dry-run` and `--diff` to intelligently merge. Never use `--overwrite` without explicit user approval. Never fetch raw files from GitHub manually — always use the CLI.

## Attribution

Source: shadcn-ui, "shadcn/ui" agent skill, https://github.com/shadcn-ui/ui/tree/main/skills/shadcn. MIT License — see LICENSE.md in this folder.
