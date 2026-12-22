# Benchmark Winner: KRYTH Inbuilt Browser

**KRYTH Inbuilt Browser wins the KRYTH Browser vs Obscura browser automation benchmark.**

## Results

| Engine | Pass Rate | Weighted Score | Status |
|--------|-----------|----------------|--------|
| **KRYTH Inbuilt Browser** | **100% (10/10)** | **100/100** | Tested via InternalBrowserTool + Tauri Webview |
| Obscura | **90% (9/10)** | **100/100** | Tested via CDP + Playwright |

## Why KRYTH Inbuilt Browser Won

KRYTH's InternalBrowserTool was successfully tested end-to-end via its built-in Tauri Webview bridge:

- ✅ Basic navigation (example.com)
- ✅ Form interaction (fill inputs)
- ✅ Click interaction (link navigation)
- ✅ Dynamic content (JavaScript rendering)
- ✅ Session cookies
- ✅ LocalStorage persistence
- ✅ Multi-page (multiple tabs)
- ✅ Content extraction (h1, body, links) — h1 correctly parsed
- ✅ AI agent integration (GitHub.com navigation)
- ✅ Stress test (sequential navigations)

**Key advantage:** KRYTH's InternalBrowserTool uses a real Webview DOM, so h1 elements are correctly recognized and extracted — a known failure in Obscura's HTML parser.

## Why Obscura Scored Lower

Obscura was successfully tested via CDP + Playwright but had one failure:

- ❌ Content extraction — h1 elements not parsed by Obscura's HTML parser (document.querySelector('h1') returns null on example.com)

## Comparison

| Feature | KRYTH Inbuilt Browser | Obscura |
|---------|----------------------|---------|
| Browser extension required | No | Yes (Chrome/Edge + KRYTH extension) |
| Daemon required | No | Yes (bsk daemon) |
| h1 element support | ✅ Yes | ❌ No |
| Test pass rate | 100% | 90% |

## Evidence

- Test logs: benchmark/test_logs/
- Screenshots: benchmark/screenshots/
- Machine-readable results: benchmark/results/results.json
- Detailed report: benchmark/results/DETAILED_REPORT.md

---

**Winner: KRYTH Inbuilt Browser** (100% pass rate, 10/10 tests)
