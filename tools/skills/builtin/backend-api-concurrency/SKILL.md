---
name: backend-api-concurrency
description: Non-blocking async/threads, detached servers, clean APIs.
---

# Backend, APIs & Concurrency

Keep event loops and UI threads responsive, validate inputs at boundaries, and enforce clean API contracts.

- **Never block event loops or UI threads:** Offload blocking subprocesses, file I/O, or network calls to async/worker threads. Never hold synchronous locks across `.await` or slow I/O.
- **Background processes:** Detach long-running servers/watchers and return immediately once spawned/listening—never block waiting for process exit.
- **Production API patterns:** Validate inputs at boundaries, use accurate HTTP status codes (`201`, `204`, `400`, `401`, `403`, `404`, `422`), return structured errors, use cursor pagination for large lists, and cap/truncate oversized payloads.
