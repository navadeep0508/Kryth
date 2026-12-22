---
name: react-typescript
description: Component architecture, type safety, state management and performance for the KRYTH desktop UI.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: react; typescript; component; re-render; rerender; frontend; zustand; vitest
  stack: react
  phase: implement
---

# React + TypeScript (KRYTH desktop)

The renderer renders data and requests typed operations. It never executes shell
commands and never enforces approvals.

## Component architecture

- One component, one responsibility. Panels compose; they do not reach across
  the tree for state.
- Props are the public API: explicit, typed, no boolean soup (`isCompact`,
  `isReadOnly` beat `mode: string`).
- Keep presentational pieces pure; side effects live in hooks or the store.
- Extract a component when it is reused **or** when its section has its own
  loading/error state — not merely because a file got long.

## Type safety

- `strict` TypeScript. No `any`; use `unknown` plus a narrow at the boundary.
- Bridge payloads are typed in `src/types/bridge.ts`; when a Rust/Python contract
  changes, update the generated/typed surface and the consumer together.
- Discriminated unions for stateful UI (`{status:'idle'} | {status:'error', message}`)
  instead of parallel booleans.
- Exhaustive `switch` with a `never` check for union handling.

## State

- Server/bridge state and UI state are different. Bridge events update the store;
  local UI state stays in `useState`.
- Zustand selectors must be narrow (`useStore(s => s.field)`) — selecting whole
  objects re-renders the tree on every event.
- Never derive state you can compute; never store what the bridge already sends.
- No tokens, session secrets, or credentials in React state, logs, or DOM.

## Performance

- Measure first: React DevTools profiler or a timing log, then optimize the
  actual hot component.
- Stabilize identities: memoize callbacks passed to memoized children, keep list
  `key`s stable and meaningful.
- Virtualize long timelines/lists; avoid rendering thousands of rows.
- Batch high-frequency bridge events; do not re-render per byte of streamed text.

## Testing

- Vitest + React Testing Library. Test user-visible behavior ("shows the error
  banner after a rejected approval"), not implementation details.
- Mock the bridge client, never the store internals.
- Add a regression test whenever you fix a UI bug that a test could have caught.

```
cd apps/desktop
rtk npm run type-check
rtk npx vitest run
```

## Design system

Use existing tokens (`apps/desktop/src/styles/tokens.css`, Tailwind theme) and
existing primitives. No ad-hoc colors, gradients, glassmorphism, or new spacing
scales; the design skills own visual direction when a task needs it.
