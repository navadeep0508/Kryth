---
name: react-ts-performance
description: Cut async waterfalls, slim bundles, prevent UI freezes.
---

# Frontend & React / TypeScript Performance

Keep bundles lean, eliminate async waterfalls, and prevent UI thread freezes and re-render storms.

- **Eliminate waterfalls:** Check cheap synchronous conditions before `await`; run independent async work in parallel (`Promise.all`).
- **Keep bundles lean:** Import directly instead of heavy barrel files; lazy-load heavy non-critical views; virtualize large tables/lists.
- **Prevent UI freezes & re-render storms:**
  - Derive state during render instead of syncing with `useEffect`.
  - Buffer high-frequency streams (tokens, terminal logs, scroll) in `useRef` and flush at most once per animation frame (`requestAnimationFrame`) or every 50–100ms.
  - Use `startTransition` / `useDeferredValue` for non-urgent updates, functional `setState`, and `Set`/`Map` for O(1) lookups.
