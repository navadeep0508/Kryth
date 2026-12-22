---
name: browser-testing
description: Exercise a web app with KRYTH's own browser tools and report verifiable evidence.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: browser; web page; screenshot; e2e; playwright; ui test; localhost page
  phase: test
---

# Browser Testing with KRYTH Browser

KRYTH has exactly one browser automation system. This skill uses it and never
introduces a competing one.

## Hard rules

- Use the existing KRYTH browser tools/MCP integrations (`browser`, `browser__*`).
  Do not install, import, or drive another browser agent, and do not add a second
  Playwright-driven execution path that owns pages, profiles or approvals.
- Respect existing browser ownership, target locks and approval requirements. If
  the browser is owned by another session, wait or ask; do not steal it.
- Preserve verified-state handling: report what the page actually showed, with
  the snapshot or console output that proves it.
- Playwright is acceptable as a *test library* inside an existing test project
  (e.g. component/E2E specs), never as KRYTH's runtime browser.

## Test loop

1. **Target** — open the page (dev server URL first: `http://127.0.0.1:<port>`).
2. **Observe** — read the accessibility snapshot before acting; uids expire on
   change, so re-read after every navigation or human input.
3. **Act** — click/type through the intended user path, then check console and
   network for errors.
4. **Assert** — verify visible text/state, not "it looked fine". Capture the exact
   message or element text you observed.
5. **Clean up** — close tabs you opened; do not leave dev servers you started
   running unless the user needs them (record the PID if you do).

## What to test

- The changed behavior on its real route, plus the failure path (validation error,
  empty state, denied approval).
- Signed-out / permission-denied states where the app has them.
- No uncaught console errors and no failed requests during the flow.

## Reporting

```
- Checked: <route/flow>
- Observed: "<exact text/state>", console: <clean|errors listed>
- Not checked: <what you did not exercise, and why>
```

A page that returns HTTP 200 is not a page that works. If you did not view it,
say so; never claim a visual result you did not see.
