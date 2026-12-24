import asyncio
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any


def _resolve_python_executable(project_dir: Path | None = None) -> str:
    """Resolve a real Python interpreter, never a PyInstaller-frozen sidecar exe."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    if project_dir is not None:
        for base in (project_dir, *project_dir.parents):
            for rel in (
                (".venv", "Scripts", "python.exe"),
                (".venv", "bin", "python"),
                ("venv", "Scripts", "python.exe"),
                ("venv", "bin", "python"),
            ):
                candidate = base.joinpath(*rel)
                if candidate.is_file():
                    return str(candidate)
            if base == base.parent:
                break
    for name in ("python", "python3", "py"):
        found = shutil.which(name)
        if found:
            return found
    return "python"

from pydantic import BaseModel, Field

from tools.base import Tool, ToolInvocation, ToolKind, ToolResult


class TestRunnerParams(BaseModel):
    ecosystem: str | None = Field(
        None,
        description="Optional ecosystem: python, javascript, typescript, rust.",
    )
    framework: str | None = Field(
        None,
        description="Optional framework: pytest, unittest, vitest, jest, cargo.",
    )
    files: list[str] = Field(
        default_factory=list,
        description="Optional test files or selectors.",
    )
    args: list[str] = Field(
        default_factory=list,
        description="Optional extra arguments passed to the test command.",
    )
    env: dict[str, str] = Field(
        default_factory=dict,
        description="Optional environment variables for the test process.",
    )
    timeout: float = Field(
        300.0,
        ge=1.0,
        le=1800.0,
        description="Maximum execution time in seconds.",
    )


_PYTHON_MARKERS = ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini", "conftest.py")
_JS_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs"}
_JS_CONFIG_PATTERNS = (
    "vitest.config.*",
    "vite.config.*",
    "jest.config.*",
)
_SUPPORTED_FRAMEWORKS = {"pytest", "unittest", "vitest", "jest", "cargo", "cargo_test"}


class _ProjectContext:
    def __init__(
        self,
        *,
        ecosystem: str,
        framework: str,
        cwd: Path,
        command: list[str],
        reason: str = "",
    ) -> None:
        self.ecosystem = ecosystem
        self.framework = framework
        self.cwd = cwd
        self.command = command
        self.reason = reason


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _walk_up(start: Path, stop: Path):
    try:
        current = start.resolve()
    except OSError:
        current = start
    try:
        root = stop.resolve()
    except OSError:
        root = stop
    while True:
        yield current
        if current == root or current.parent == current:
            break
        # Do not walk above the selected workspace root.
        try:
            current.relative_to(root)
        except ValueError:
            break
        current = current.parent


def _nearest_file(start: Path, stop: Path, names: tuple[str, ...]) -> Path | None:
    for directory in _walk_up(start, stop):
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


def _nearest_package_json(start: Path, stop: Path) -> Path | None:
    return _nearest_file(start, stop, ("package.json",))


def _package_manager(pkg_dir: Path, root: Path) -> str:
    markers = (
        ("pnpm-lock.yaml", "pnpm"),
        ("yarn.lock", "yarn"),
        ("bun.lockb", "bun"),
        ("bun.lock", "bun"),
        ("package-lock.json", "npm"),
    )
    for directory in _walk_up(pkg_dir, root):
        for filename, manager in markers:
            if (directory / filename).is_file():
                return manager
    return "npm"


def _js_command(manager: str, framework: str, pkg_dir: Path) -> list[str]:
    runner = "vitest" if framework == "vitest" else "jest"
    if framework == "vitest":
        args = ["run"]
    else:
        args = []
    if manager == "pnpm":
        return ["pnpm", "exec", runner, *args]
    if manager == "yarn":
        return ["yarn", runner, *args]
    if manager == "bun":
        return ["bun", "x", runner, *args]
    return ["npx", runner, *args]


def _detect_js_framework(pkg_dir: Path) -> tuple[str, str]:
    package = _read_json(pkg_dir / "package.json")
    scripts = package.get("scripts", {}) if isinstance(package.get("scripts"), dict) else {}
    deps = {}
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        value = package.get(key)
        if isinstance(value, dict):
            deps.update(value)
    script_text = " ".join(str(v) for v in scripts.values()).lower()
    config_text = ""
    for pattern in _JS_CONFIG_PATTERNS:
        for candidate in pkg_dir.glob(pattern):
            try:
                config_text += "\n" + candidate.read_text(encoding="utf-8", errors="replace").lower()
            except OSError:
                pass
    if (
        "vitest" in deps
        or "vitest" in script_text
        or "vitest" in config_text
        or (pkg_dir / "vitest.config.ts").exists()
        or (pkg_dir / "vitest.config.js").exists()
        or (pkg_dir / "vitest.config.mts").exists()
    ):
        return "vitest", "vitest dependency/config found in nearest package.json"
    if (
        "jest" in deps
        or "jest" in script_text
        or "jest" in config_text
        or isinstance(package.get("jest"), dict)
    ):
        return "jest", "jest dependency/config found in nearest package.json"
    return "", ""


def _detect_for_file(root: Path, selector: str) -> _ProjectContext | None:
    """Detect the framework from the target file's extension and nearest manifest."""
    raw = selector.strip()
    if not raw:
        return None
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = root / candidate
    suffix = candidate.suffix.lower()
    start = candidate if candidate.is_dir() else candidate.parent
    if not start.exists():
        # A selector such as `-k expr` or test name is not a file path.
        return None

    if suffix == ".py":
        manifest = _nearest_file(start, root, _PYTHON_MARKERS)
        project_dir = manifest.parent if manifest else root
        has_pytest = any((project_dir / marker).exists() for marker in _PYTHON_MARKERS)
        if has_pytest or suffix == ".py":
            return _ProjectContext(
                ecosystem="python",
                framework="pytest",
                cwd=project_dir,
                command=[_resolve_python_executable(project_dir), "-m", "pytest"],
                reason="Python test file resolved to nearest pytest project",
            )
    if suffix in _JS_EXTENSIONS:
        package_json = _nearest_package_json(start, root)
        if package_json is not None:
            pkg_dir = package_json.parent
            framework, reason = _detect_js_framework(pkg_dir)
            if framework:
                manager = _package_manager(pkg_dir, root)
                return _ProjectContext(
                    ecosystem="javascript",
                    framework=framework,
                    cwd=pkg_dir,
                    command=_js_command(manager, framework, pkg_dir),
                    reason=f"{reason} (package manager: {manager})",
                )
            return _ProjectContext(
                ecosystem="javascript",
                framework="",
                cwd=pkg_dir,
                command=[],
                reason=(
                    f"Nearest package.json ({package_json}) declares neither Vitest nor Jest. "
                    "Add the framework to that workspace package instead of a root package."
                ),
            )
        return _ProjectContext(
            ecosystem="javascript",
            framework="",
            cwd=root,
            command=[],
            reason=f"No package.json found for TypeScript/JavaScript test file '{selector}'.",
        )
    if suffix == ".rs":
        manifest = _nearest_file(start, root, ("Cargo.toml",))
        if manifest is not None:
            return _ProjectContext(
                ecosystem="rust",
                framework="cargo",
                cwd=manifest.parent,
                command=["cargo", "test"],
                reason="Rust test file resolved to nearest Cargo.toml",
            )
    return None


def _detect_root(root: Path) -> _ProjectContext:
    # Prefer the nearest explicit JS package only when it has a test framework.
    if (root / "package.json").exists():
        framework, reason = _detect_js_framework(root)
        if framework:
            manager = _package_manager(root, root)
            return _ProjectContext(
                ecosystem="javascript",
                framework=framework,
                cwd=root,
                command=_js_command(manager, framework, root),
                reason=reason,
            )
    if any((root / marker).exists() for marker in _PYTHON_MARKERS) or list(root.glob("test_*.py")):
        python_dir = root
        if (python_dir / "tests").is_dir() or list(root.glob("test_*.py")) or (
            root / "pytest.ini"
        ).exists() or (root / "pyproject.toml").exists():
            return _ProjectContext(
                ecosystem="python",
                framework="pytest",
                cwd=root,
                command=[_resolve_python_executable(project_dir), "-m", "pytest"],
                reason="pytest configuration found at workspace root",
            )
    if (root / "Cargo.toml").exists():
        return _ProjectContext(
            ecosystem="rust",
            framework="cargo",
            cwd=root,
            command=["cargo", "test"],
            reason="Cargo.toml found at workspace root",
        )
    return _ProjectContext(
        ecosystem="",
        framework="",
        cwd=root,
        command=[],
        reason="No supported test framework configuration was found.",
    )


class TestRunnerTool(Tool):
    __test__ = False
    name = "test_runner"
    description = "Detect and run pytest, unittest, Vitest, Jest or cargo test with structured results."
    kind = ToolKind.BASH
    schema = TestRunnerParams

    def _detect(self, root: Path, files: list[str] | None = None) -> tuple[str, str, list[str]]:
        ctx = self._detect_context(root, files or [])
        return ctx.ecosystem, ctx.framework, list(ctx.command)

    def _detect_context(self, root: Path, files: list[str]) -> _ProjectContext:
        # Explicit file paths decide the project context first, so a .ts test
        # under apps/desktop selects Vitest even when the repo root has
        # pyproject.toml (the old root-only detector sent it to pytest).
        for selector in files:
            detected = _detect_for_file(root, selector)
            if detected is not None:
                return detected
        return _detect_root(root)

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = TestRunnerParams(**invocation.params)
        root = invocation.resolve_path(".")
        ctx = self._detect_context(root, params.files)

        requested_framework = (params.framework or "").strip().lower()
        requested_ecosystem = (params.ecosystem or "").strip().lower()
        if requested_framework:
            if requested_framework not in _SUPPORTED_FRAMEWORKS:
                return ToolResult.error_result(
                    f"Unsupported test framework '{params.framework}'. "
                    f"Supported frameworks: {', '.join(sorted(_SUPPORTED_FRAMEWORKS))}.",
                    metadata={
                        "detected": False,
                        "framework": requested_framework,
                        "ecosystem": requested_ecosystem or ctx.ecosystem,
                        "error_code": "UNSUPPORTED_FRAMEWORK",
                    },
                )
            target_framework = "cargo" if requested_framework == "cargo_test" else requested_framework
            if target_framework == "vitest":
                js_ctx = self._context_for_framework(root, params.files, "javascript")
                ctx = js_ctx or ctx
                ctx.framework = "vitest"
                ctx.ecosystem = "javascript"
                ctx.command = _js_command(_package_manager(ctx.cwd, root), "vitest", ctx.cwd)
            elif target_framework == "jest":
                js_ctx = self._context_for_framework(root, params.files, "javascript")
                ctx = js_ctx or ctx
                ctx.framework = "jest"
                ctx.ecosystem = "javascript"
                ctx.command = _js_command(_package_manager(ctx.cwd, root), "jest", ctx.cwd)
            elif target_framework == "unittest":
                ctx.ecosystem = "python"
                ctx.framework = "unittest"
                ctx.command = [_resolve_python_executable(ctx.cwd or root), "-m", "unittest", "discover"]
            elif target_framework == "cargo":
                rust_ctx = self._context_for_framework(root, params.files, "rust")
                ctx = rust_ctx or ctx
                ctx.ecosystem = "rust"
                ctx.framework = "cargo"
                ctx.command = ["cargo", "test"]
            else:  # pytest
                py_ctx = self._context_for_framework(root, params.files, "python")
                ctx = py_ctx or ctx
                ctx.ecosystem = "python"
                ctx.framework = "pytest"
                ctx.command = [_resolve_python_executable(ctx.cwd or root), "-m", "pytest"]

        if requested_ecosystem:
            if requested_ecosystem not in {"python", "javascript", "typescript", "rust"}:
                return ToolResult.error_result(
                    f"Unsupported test ecosystem '{params.ecosystem}'. "
                    "Supported ecosystems: python, javascript, typescript, rust.",
                    metadata={"detected": False, "ecosystem": requested_ecosystem},
                )

        if not ctx.ecosystem or not ctx.framework or not ctx.command:
            return ToolResult.error_result(
                "Could not detect a supported test framework. "
                + (ctx.reason or "Provide a test file under a package with Vitest/Jest, pytest, or Cargo configuration."),
                metadata={
                    "detected": False,
                    "ecosystem": requested_ecosystem or ctx.ecosystem,
                    "cwd": str(ctx.cwd),
                    "reason": ctx.reason,
                },
            )

        command = list(ctx.command)
        command.extend(str(arg) for arg in params.args if str(arg).strip())

        # Targeted files/selectors, relative to the selected project cwd so a
        # monorepo workspace command resolves paths inside that package.
        for file_or_selector in params.files:
            selector = str(file_or_selector).strip()
            if not selector:
                continue
            if ctx.framework == "cargo":
                candidate = Path(selector)
                if not candidate.is_absolute():
                    candidate = root / candidate
                parts = [p.lower() for p in candidate.parts]
                if candidate.suffix.lower() == ".rs" and "tests" in parts:
                    command.extend(["--test", candidate.stem])
                elif candidate.suffix.lower() == ".rs":
                    command.append(candidate.stem)
                else:
                    command.append(selector)
                continue
            candidate = Path(selector)
            if not candidate.is_absolute():
                candidate = root / candidate
            try:
                rel = candidate.resolve().relative_to(ctx.cwd.resolve())
                command.append(str(rel))
            except Exception:
                command.append(selector)

        started = time.monotonic()
        child_env = os.environ.copy()
        for key, value in (params.env or {}).items():
            if str(key).strip():
                child_env[str(key)] = str(value)
        import shutil

        executable = shutil.which(command[0]) or command[0]
        try:
            proc = await asyncio.create_subprocess_exec(
                executable,
                *command[1:],
                cwd=str(ctx.cwd),
                env=child_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=getattr(asyncio.subprocess, "CREATE_NO_WINDOW", 0),
            )
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(),
                timeout=float(params.timeout),
            )
        except asyncio.TimeoutError:
            if "proc" in locals():
                proc.kill()
                await proc.communicate()
            duration = time.monotonic() - started
            return ToolResult.error_result(
                f"Test run timed out after {params.timeout:g}s.",
                metadata={
                    "framework": ctx.framework,
                    "ecosystem": ctx.ecosystem,
                    "cwd": str(ctx.cwd),
                    "command": command,
                    "duration_ms": int(duration * 1000),
                    "timed_out": True,
                    "cancelled": False,
                },
            )
        except FileNotFoundError as exc:
            return ToolResult.error_result(
                f"Could not start test command {command[0]!r}: {exc}",
                metadata={
                    "framework": ctx.framework,
                    "ecosystem": ctx.ecosystem,
                    "cwd": str(ctx.cwd),
                    "command": command,
                    "error_code": "COMMAND_NOT_FOUND",
                },
            )

        duration = time.monotonic() - started
        stdout = stdout_b.decode("utf-8", "replace")
        stderr = stderr_b.decode("utf-8", "replace")
        combined = f"{stdout}\n{stderr}".strip()
        total, passed, failed, skipped = self._parse_counts(ctx.framework, combined)
        exit_code = proc.returncode
        success = exit_code == 0
        summary = {
            "framework": ctx.framework,
            "ecosystem": ctx.ecosystem,
            "command": command,
            "cwd": str(ctx.cwd),
            "reason": ctx.reason,
            "duration_ms": int(duration * 1000),
            "exit_code": exit_code,
            "total": total,
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "timed_out": False,
            "cancelled": False,
        }
        output = combined[-12000:] if combined else f"Test command completed with exit code {exit_code}."
        if success:
            return ToolResult.success_result(
                output,
                exit_code=exit_code,
                metadata=summary,
                verification={"passed": True, "verified": True, "expected_state_verified": True},
                execution_status=None,
            )
        return ToolResult.error_result(
            f"Tests failed or the test process returned exit code {exit_code}.",
            output=output,
            exit_code=exit_code,
            metadata=summary,
        )

    @staticmethod
    def _context_for_framework(
        root: Path,
        files: list[str],
        ecosystem: str,
    ) -> _ProjectContext | None:
        """Locate the nearest project directory for an explicitly chosen framework."""
        start_candidates: list[Path] = []
        for selector in files:
            candidate = Path(str(selector).strip())
            if not candidate.is_absolute():
                candidate = root / candidate
            if candidate.exists():
                start_candidates.append(candidate if candidate.is_dir() else candidate.parent)
        if not start_candidates:
            start_candidates = [root]
        for start in start_candidates:
            if ecosystem == "javascript":
                pkg = _nearest_package_json(start, root)
                if pkg is not None:
                    return _ProjectContext(
                        ecosystem="javascript",
                        framework="",
                        cwd=pkg.parent,
                        command=[],
                        reason="nearest package.json selected",
                    )
            elif ecosystem == "python":
                manifest = _nearest_file(start, root, _PYTHON_MARKERS)
                if manifest is not None:
                    return _ProjectContext(
                        ecosystem="python",
                        framework="",
                        cwd=manifest.parent,
                        command=[],
                        reason="nearest Python test manifest selected",
                    )
            elif ecosystem == "rust":
                manifest = _nearest_file(start, root, ("Cargo.toml",))
                if manifest is not None:
                    return _ProjectContext(
                        ecosystem="rust",
                        framework="",
                        cwd=manifest.parent,
                        command=[],
                        reason="nearest Cargo.toml selected",
                    )
        if community_root := root:
            if ecosystem == "python":
                return _ProjectContext(
                    ecosystem="python",
                    framework="",
                    cwd=community_root,
                    command=[],
                )
            if ecosystem == "javascript" and (community_root / "package.json").exists():
                return _ProjectContext(
                    ecosystem="javascript",
                    framework="",
                    cwd=community_root,
                    command=[],
                )
            if ecosystem == "rust" and (community_root / "Cargo.toml").exists():
                return _ProjectContext(
                    ecosystem="rust",
                    framework="",
                    cwd=community_root,
                    command=[],
                )
        return None

    @staticmethod
    def _parse_counts(framework: str, output: str) -> tuple[int, int, int, int]:
        pytest_match = re.search(r"(?:(\d+) failed, )?(?:(\d+) passed)?(?:, )?(?:(\d+) skipped)?", output)
        if framework == "pytest" and pytest_match:
            failed = int(pytest_match.group(1) or 0)
            passed = int(pytest_match.group(2) or 0)
            skipped = int(pytest_match.group(3) or 0)
            if passed or failed or skipped:
                return passed + failed + skipped, passed, failed, skipped

        cargo_match = re.search(r"(\d+) passed(?:; (\d+) failed)?(?:; (\d+) ignored)?", output)
        if framework == "cargo" and cargo_match:
            passed = int(cargo_match.group(1))
            failed = int(cargo_match.group(2) or 0)
            skipped = int(cargo_match.group(3) or 0)
            return passed + failed + skipped, passed, failed, skipped

        match = re.search(
            r"Tests:\s+(?:(\d+) failed,\s*)?(?:(\d+) passed,\s*)?(?:(\d+) skipped,\s*)?(\d+) total",
            output,
        )
        if match:
            failed = int(match.group(1) or 0)
            passed = int(match.group(2) or 0)
            skipped = int(match.group(3) or 0)
            total = int(match.group(4))
            return total, passed, failed, skipped
        return 0, 0, 0, 0
