"""Entry point for `python -m kryth.bridge`."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

# In PyInstaller onefile mode, bundled .tiktoken encoding files live under
# sys._MEIPASS/scripts/tiktoken_cache/. Point tiktoken's cache there so
# cl100k_base and other encodings work without internet access.
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    _bundled_cache = os.path.join(sys._MEIPASS, "scripts", "tiktoken_cache")
    if os.path.isdir(_bundled_cache):
        os.environ.setdefault("TIKTOKEN_CACHE_DIR", _bundled_cache)

# Ensure repository root is first on sys.path (avoids shadowing packages like `prompts`).
_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _fast_describe(cwd: Path | None, data_root: Path | None) -> dict[str, object]:
    """Return --describe launch JSON in milliseconds without importing Agent."""
    if data_root is not None:
        root = data_root.expanduser().resolve()
    else:
        from config.loader import get_data_dir

        root = (get_data_dir() / "desktop").expanduser().resolve()
    vite_url = (os.environ.get("KRYTH_DESKTOP_VITE_URL") or "").strip() or None
    args = ["-u", "-m", "kryth.bridge"]
    if cwd is not None:
        args.extend(["--cwd", str(cwd.resolve())])
    args.extend(["--data-root", str(root)])
    try:
        from importlib.metadata import version

        pkg_ver = version("kryth")
    except Exception:
        pkg_ver = "0.1.0"
    return {
        "protocolVersion": 1,
        "bridgeProtocolVersion": "1.0",
        "serviceName": "kryth-bridge",
        "serviceVersion": pkg_ver,
        "profile": "python",
        "executablePath": sys.executable,
        "executableArgs": args,
        "dataRoot": str(root),
        "discoveryPath": str(root / "bridge.discovery.json"),
        "lockPath": str(root / "bridge.lock"),
        "defaultWebUiMode": "vite" if vite_url else "service",
        "viteUrl": vite_url,
        "modes": ["ws"],
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="KRYTH desktop WebSocket bridge")
    parser.add_argument("--ws", action="store_true", help="Accepted for compatibility; WebSocket is the default")
    parser.add_argument("--host", default="127.0.0.1", help="WebSocket bind host")
    parser.add_argument("--port", type=int, default=0, help="WebSocket bind port (0 = OS-assigned)")
    parser.add_argument("--token", default=None, help="Explicit WebSocket service token")
    parser.add_argument("--cwd", type=Path, default=None, help="Working directory")
    parser.add_argument("--resume", default=None, help="Session ID or prefix to resume")
    parser.add_argument("--upgrade-notice", default=None, help="Optional upgrade notice string")
    parser.add_argument("--describe", action="store_true", help="Print launch metadata JSON and exit")
    parser.add_argument("--data-root", type=Path, default=None, help="Desktop discovery/lock directory")
    parser.add_argument("--webui-dist", type=Path, default=None, help="Static WebUI bundle directory")
    parser.add_argument("--gui-launch", action="store_true", help="Launched by desktop shell")
    parser.add_argument("--no-debug-console", action="store_true", help="Accepted for desktop launcher compatibility")

    args = parser.parse_args(argv)
    if args.describe:
        sys.stdout.write(
            json.dumps(_fast_describe(args.cwd, args.data_root), ensure_ascii=False) + "\n"
        )
        sys.stdout.flush()
        return

    from kryth.bridge.server import run_bridge_cli

    run_bridge_cli(
        cwd=args.cwd,
        resume=args.resume,
        ws=True,
        host=args.host,
        port=args.port,
        service_token=args.token,
        upgrade_notice=args.upgrade_notice,
        describe=False,
        data_root=args.data_root,
        webui_dist=args.webui_dist,
        gui_launch=bool(args.gui_launch),
    )


if __name__ == "__main__":
    main()
