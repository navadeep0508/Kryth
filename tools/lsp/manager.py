"""Lightweight manager for local language-server diagnostics.

The manager is deliberately defensive: if a requested language server is not
installed, or a diagnostic query fails for any reason, callers receive an empty
list instead of an exception. This keeps tool execution robust in minimal
environments while still surfacing diagnostics when a server is available.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


class LSPManager:
    """Best-effort diagnostics provider backed by fast syntax & language-server checks."""

    def __init__(self, cwd: str | Path | None = None) -> None:
        self.cwd = Path(cwd).resolve() if cwd else Path.cwd()
        self._processes: list[subprocess.Popen[Any]] = []

    def _find_tsconfig(self, target: Path) -> Path | None:
        cur = target.parent
        cwd_resolved = self.cwd.resolve()
        while True:
            cand = cur / "tsconfig.json"
            if cand.is_file():
                return cand
            if cur == cwd_resolved or cur.parent == cur:
                break
            cur = cur.parent
        return None

    def _find_local_tsc(self, start: Path) -> str | None:
        names = ("tsc.cmd", "tsc") if os.name == "nt" else ("tsc",)
        cur = start
        cwd_resolved = self.cwd.resolve()
        while True:
            bin_dir = cur / "node_modules" / ".bin"
            for name in names:
                cand = bin_dir / name
                if cand.is_file():
                    return str(cand)
            if cur == cwd_resolved or cur.parent == cur:
                break
            cur = cur.parent
        return shutil.which("tsc")

    def _server_for_path(self, path: Path) -> str | None:
        suffix = path.suffix.lower()
        if suffix == ".py":
            return shutil.which("pyright") or shutil.which("pyright-langserver")
        if suffix in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}:
            return self._find_local_tsc(path.parent) or shutil.which("typescript-language-server")
        if suffix == ".rs":
            return shutil.which("rust-analyzer")
        return None

    def get_diagnostics(self, path: str | Path) -> list[str]:
        """Return human-readable diagnostics for *path*, or ``[]`` on pass/unavailable."""
        try:
            target = Path(path)
            if not target.is_absolute():
                target = (self.cwd / target).resolve()
            if not target.is_file():
                return []

            suffix = target.suffix.lower()
            if suffix == ".py":
                syntax_diags = self._python_ast_diagnostics(target)
                if syntax_diags:
                    return syntax_diags
                server = shutil.which("pyright") or shutil.which("pyright-langserver")
                return self._pyright_diagnostics(server, target) if server else []

            if suffix == ".json":
                return self._json_diagnostics(target)

            if suffix in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}:
                tsconfig = self._find_tsconfig(target)
                if suffix in {".js", ".jsx", ".mjs", ".cjs"} and tsconfig is None:
                    return []
                tsc = self._find_local_tsc(target.parent)
                if tsc:
                    return self._tsc_diagnostics(tsc, target, tsconfig=tsconfig)
                return []

            # rust-analyzer and other servers are not queried in one-shot mode;
            # silent no-op keeps edits non-blocking when unavailable.
            return []
        except Exception:
            return []

    def _python_ast_diagnostics(self, target: Path) -> list[str]:
        try:
            source = target.read_text(encoding="utf-8", errors="replace")
            ast.parse(source, filename=str(target))
            return []
        except SyntaxError as exc:
            line = exc.lineno or 1
            return [f"error (line {line}): SyntaxError: {exc.msg}"]
        except Exception:
            return []

    def _json_diagnostics(self, target: Path) -> list[str]:
        try:
            source = target.read_text(encoding="utf-8", errors="replace")
            json.loads(source)
            return []
        except json.JSONDecodeError as exc:
            return [f"error (line {exc.lineno}, col {exc.colno}): JSONDecodeError: {exc.msg}"]
        except Exception:
            return []

    def _pyright_diagnostics(self, server: str, target: Path) -> list[str]:
        try:
            proc = subprocess.run(
                [server, "--outputjson", str(target)],
                cwd=str(self.cwd),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0 and not (proc.stdout or "").strip():
                return []
            payload = json.loads(proc.stdout or "{}")
            diagnostics: list[str] = []
            for item in payload.get("generalDiagnostics", []) or []:
                severity = item.get("severity", "error")
                message = item.get("message", "")
                line = (item.get("range", {}).get("start", {}) or {}).get("line")
                if line is None:
                    diagnostics.append(f"{severity}: {message}")
                else:
                    diagnostics.append(f"{severity} (line {line + 1}): {message}")
            return diagnostics[:30]
        except Exception:
            return []

    def _tsc_diagnostics(
        self,
        server: str,
        target: Path,
        *,
        tsconfig: Path | None = None,
    ) -> list[str]:
        try:
            if tsconfig is not None:
                cmd = [server, "--noEmit", "--pretty", "false", "-p", str(tsconfig)]
                run_cwd = str(tsconfig.parent)
            else:
                cmd = [server, "--noEmit", "--pretty", "false", str(target)]
                run_cwd = str(self.cwd)
            proc = subprocess.run(
                cmd,
                cwd=run_cwd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0:
                return []
            output = (proc.stdout or "") + (proc.stderr or "")
            lines = [line.strip() for line in output.splitlines() if line.strip()]
            target_lines = [line for line in lines if target.name in line]
            return (target_lines or lines)[:30]
        except Exception:
            return []

    def shutdown(self) -> None:
        """Terminate any spawned language-server processes."""
        for proc in list(self._processes):
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._processes.clear()