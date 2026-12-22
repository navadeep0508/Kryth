# Performance targets

Status: provisional targets pending Windows measurement; no target is yet verified.

| Measure | Target | Measurement method |
|---|---:|---|
| Warm launch to interactive shell | <= 3 s | Median of 10 runs on documented Windows reference machine |
| Sidecar readiness after process start | <= 5 s | Time to identity-validated `/health`, 10 runs |
| Prompt-to-first-event transport overhead | <= 150 ms p95 excluding model latency | Local bridge synthetic fixture plus real-runtime smoke |
| UI event render for ordinary text chunk | <= 50 ms p95 | Browser/Tauri performance trace with fixed stream |
| Idle desktop memory (excluding WebView baseline) | <= 350 MB | Process tree measurement after 2 min idle |

Document hardware, WebView/runtime versions, fixture sizes and measurement variance before changing a target. Benchmark release builds; development-mode results are not release evidence. Do not optimize without a measured bottleneck.
