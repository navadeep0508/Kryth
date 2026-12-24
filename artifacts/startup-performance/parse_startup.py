import json
import os
import re
import statistics
from datetime import datetime

log = os.path.join(os.environ["LOCALAPPDATA"], "com.kryth.desktop", "logs", "startup.log")
lines = open(log, encoding="utf-8", errors="ignore").read().splitlines()
runs = []
cur = None
for line in lines:
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z)\s+", line)
    if not m:
        continue
    ts = datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
    if "KRYTH Desktop starting" in line:
        cur = {"t0": ts}
        runs.append(cur)
    elif cur:
        if "Tauri setup complete elapsed_ms=" in line:
            cur["tauri_setup_ms"] = int(re.search(r"elapsed_ms=(\d+)", line).group(1))
        elif "Starting KRYTH sidecar" in line:
            cur["t_spawn_req"] = ts
            cur["spawn_delay_ms"] = round((ts - cur["t0"]).total_seconds() * 1000)
        elif "config_loaded_ms=" in line:
            if "t_spawn_req" in cur:
                cur["py_extract_to_config_ms"] = round((ts - cur["t_spawn_req"]).total_seconds() * 1000)
            cur["config_loaded_ms"] = float(re.search(r"config_loaded_ms=([\d.]+)", line).group(1))
        elif "bridge_bound_ms=" in line:
            cur["bridge_bound_ms"] = float(re.search(r"bridge_bound_ms=([\d.]+)", line).group(1))
        elif "agent_open_ms=" in line:
            cur["agent_open_ms"] = float(re.search(r"agent_open_ms=([\d.]+)", line).group(1))
        elif "service_ready_ms=" in line:
            cur["service_ready_ms"] = float(re.search(r"service_ready_ms=([\d.]+)", line).group(1))
        elif "start_bridge ready" in line:
            cur["start_bridge_ms"] = int(re.search(r"elapsed_ms=(\d+)", line).group(1))
        elif "bridge_connect established" in line:
            cur["total_to_ws_ms"] = round((ts - cur["t0"]).total_seconds() * 1000)
        elif "warmup_done_ms=" in line:
            cur["warmup_done_ms"] = float(re.search(r"warmup_done_ms=([\d.]+)", line).group(1))

complete = [r for r in runs if "total_to_ws_ms" in r][-6:]
for idx, r in enumerate(complete, 1):
    print(
        f"Run {idx}: total_ws={r['total_to_ws_ms']}ms | tauri_setup={r.get('tauri_setup_ms')}ms | "
        f"spawn_at={r.get('spawn_delay_ms')}ms | py_extract={r.get('py_extract_to_config_ms')}ms | "
        f"bridge_bound={r.get('bridge_bound_ms')}ms | svc_ready={r.get('service_ready_ms')}ms | "
        f"agent_open={r.get('agent_open_ms')}ms"
    )
totals = [r["total_to_ws_ms"] for r in complete]
print(f"Median={statistics.median(totals):.0f}ms Min={min(totals)}ms Max={max(totals)}ms")
