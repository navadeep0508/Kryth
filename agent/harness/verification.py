"""Deterministic post-write verification.

The gate runs, in order, the checks that catch the mistakes models repeat:

1. third-party imports that no manifest declares (fail fast, exact file:line),
2. the workspace's fast static check (tsc / ruff / cargo check),
3. lazy stubs in the lines the write added,
4. the matching fast unit tests for changed logic files,
5. the DOM audit of a live preview, including runtime errors.

Failures come back as a short ``file:line`` feedback block so the model can
repair them. The gate halts when the exact same failure repeats or when the
retry budget is spent.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable

from agent.harness.code_analysis import (
    find_missing_packages,
    find_orphaned_files,
    find_stub_markers,
)
from agent.harness.session_state import (
    added_lines,
    clear_added_lines,
    clear_dirty_code_files,
    created_files,
    dirty_code_files,
    is_code_file,
)

MAX_DIAGNOSTIC_LINES = 15
MAX_VERIFICATION_ATTEMPTS = 3

Runner = Callable[[list[str], Path, float], "subprocess.CompletedProcess[str]"]


@dataclass
class VerificationOutcome:
    name: str
    command: list[str]
    ok: bool
    returncode: int = 0
    lines: list[str] = field(default_factory=list)

    @property
    def signature(self) -> str:
        body = "\n".join(self.lines) or f"{self.name}:{self.returncode}"
        return hashlib.sha1(body.encode("utf-8", "ignore")).hexdigest()


def _default_runner(
    command: list[str],
    cwd: Path,
    timeout: float,
) -> "subprocess.CompletedProcess[str]":
    # CREATE_NO_WINDOW: the checks (tsc, ruff, cargo, npm, pytest) are console
    # programs. Without this flag each one flashes a black console window on
    # the user's desktop after every write.
    return subprocess.run(
        command,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def select_diagnostic_lines(output: str, limit: int = MAX_DIAGNOSTIC_LINES) -> list[str]:
    """Keep the most useful diagnostic lines, capped at `limit`."""
    if not output:
        return []
    kept: list[str] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        lower = line.lower()
        useful = (
            ("error" in lower)
            or ("warning" in lower and "file:" in line)
            or (".tsx:" in line or ".ts:" in line or ".py:" in line or ".rs:" in line)
            or line.startswith("File ")
            or line.startswith("-->")
        )
        if useful:
            kept.append(line[:300])
        if len(kept) >= limit:
            break
    if not kept:
        kept = [line.strip()[:300] for line in output.splitlines() if line.strip()][:limit]
    return kept[:limit]


def _local_bin(cwd: Path, name: str) -> str | None:
    candidates = [cwd / "node_modules" / ".bin" / name]
    if sys.platform == "win32":
        candidates.insert(0, cwd / "node_modules" / ".bin" / f"{name}.cmd")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


_TEST_SUFFIX_RE = re.compile(r"(\.(test|spec)\.[jt]sx?)$")


class PostWriteVerifier:
    """Runs the fast checks for the languages and logic that were touched."""

    def __init__(
        self,
        cwd: Path | str,
        *,
        runner: Runner | None = None,
        timeout: float = 180.0,
        test_timeout: float = 120.0,
        max_lines: int = MAX_DIAGNOSTIC_LINES,
        allow_execution: bool = True,
        check_imports: bool = True,
        check_stubs: bool = True,
        run_targeted_tests: bool = True,
    ) -> None:
        self.cwd = Path(cwd)
        self._runner = runner or _default_runner
        self.timeout = timeout
        self.test_timeout = test_timeout
        self.max_lines = max_lines
        self.allow_execution = allow_execution
        self.check_imports = check_imports
        self.check_stubs = check_stubs
        self.run_targeted_tests = run_targeted_tests

    # -- planning ----------------------------------------------------------

    def _suites(self, paths: Iterable[Path]) -> list[tuple[str, list[str]]]:
        suffixes = {path.suffix.lower() for path in paths if path.suffix}
        suites: list[tuple[str, list[str]]] = []

        if suffixes & {".ts", ".tsx", ".js", ".jsx"} and (self.cwd / "tsconfig.json").is_file():
            tsc = _local_bin(self.cwd, "tsc")
            command = [tsc, "--noEmit"] if tsc else ["npx", "tsc", "--noEmit"]
            if tsc or shutil.which("npx"):
                suites.append(("tsc", command))

        py_files = [str(path) for path in paths if path.suffix.lower() == ".py"]
        if py_files:
            ruff = shutil.which("ruff")
            if ruff:
                suites.append(("ruff", [ruff, "check", *py_files]))
            elif (self.cwd / "pyproject.toml").is_file() or (self.cwd / "ruff.toml").is_file():
                if shutil.which(sys.executable):
                    suites.append(("ruff", [sys.executable, "-m", "ruff", "check", *py_files]))

        if any(path.suffix.lower() == ".rs" for path in paths) and (self.cwd / "Cargo.toml").is_file():
            if shutil.which("cargo"):
                suites.append(("cargo", ["cargo", "check", "--message-format", "short", "--quiet"]))

        return suites

    def _matching_tests(self, paths: Iterable[Path]) -> tuple[str, list[str]] | None:
        """Fast unit tests that cover the changed logic files."""
        py_targets: list[Path] = []
        js_targets: list[Path] = []
        tests_dir = self.cwd / "tests"

        for path in paths:
            stem = path.stem
            if path.suffix.lower() == ".py" and not stem.startswith("test_"):
                for candidate in (
                    tests_dir / f"test_{stem}.py",
                    path.parent / f"test_{stem}.py",
                    tests_dir / f"{stem}_test.py",
                ):
                    if candidate.is_file() and candidate not in py_targets:
                        py_targets.append(candidate)
                        break
                else:
                    if tests_dir.is_dir():
                        try:
                            nested = sorted(tests_dir.glob(f"**/test_{stem}.py"))[:1]
                        except OSError:
                            nested = []
                        if nested and nested[0] not in py_targets:
                            py_targets.append(nested[0])

            if path.suffix.lower() in {".ts", ".tsx", ".js", ".jsx"} and not _TEST_SUFFIX_RE.search(path.name):
                for suffix in (".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx", ".test.js"):
                    candidate = path.with_name(f"{stem}{suffix}")
                    if candidate.is_file() and candidate not in js_targets:
                        js_targets.append(candidate)
                        break
                else:
                    for folder in ("__tests__", "tests"):
                        candidate = path.parent / folder / f"{stem}.test.tsx"
                        if candidate.is_file() and candidate not in js_targets:
                            js_targets.append(candidate)
                            break

        if py_targets and (self.cwd / "pyproject.toml").is_file() or (
            py_targets and (self.cwd / "pytest.ini").is_file()
        ) or py_targets and (tests_dir.is_dir()):
            return (
                "pytest-targeted",
                [sys.executable, "-m", "pytest", *[str(p) for p in py_targets], "-q", "--tb=short", "-p", "no:cacheprovider"],
            )

        if js_targets:
            vitest = _local_bin(self.cwd, "vitest")
            if vitest:
                return ("vitest-targeted", [vitest, "run", *[str(p) for p in js_targets]])

        return None

    async def _run(self, name: str, command: list[str], timeout: float | None = None) -> VerificationOutcome:
        try:
            completed = await asyncio.to_thread(
                self._runner, command, self.cwd, timeout or self.timeout
            )
        except (OSError, subprocess.SubprocessError, subprocess.TimeoutExpired) as exc:
            return VerificationOutcome(
                name=name,
                command=command,
                ok=False,
                returncode=-1,
                lines=[f"{name} could not run: {exc}"],
            )
        output = f"{completed.stdout or ''}\n{completed.stderr or ''}".strip()
        ok = completed.returncode == 0
        return VerificationOutcome(
            name=name,
            command=command,
            ok=ok,
            returncode=int(completed.returncode or 0),
            lines=[] if ok else select_diagnostic_lines(output, self.max_lines),
        )

    async def verify(
        self,
        paths: Iterable[str | Path],
        *,
        allow_stubs: bool = False,
    ) -> list[VerificationOutcome]:
        resolved = [Path(str(path)) for path in paths if is_code_file(str(path))]
        if not resolved:
            return []

        outcomes: list[VerificationOutcome] = []

        # 1. Hallucinated packages fail before any compiler runs.
        if self.check_imports:
            missing = find_missing_packages(self.cwd, resolved)
            if missing:
                outcomes.append(
                    VerificationOutcome(
                        name="dependency-check",
                        command=[],
                        ok=False,
                        returncode=1,
                        lines=missing[: self.max_lines],
                    )
                )
                return outcomes

        # 2. Lazy stubs in the lines this write added (static, always on).
        if self.check_stubs and not allow_stubs:
            findings: list[str] = []
            wanted = {str(path).replace("\\", "/").lower() for path in resolved}
            for raw_path, lines in added_lines(self.cwd).items():
                normalized = str(raw_path).replace("\\", "/").lower()
                if normalized not in wanted and Path(normalized).name not in {
                    Path(path).name for path in wanted
                }:
                    continue
                for finding in find_stub_markers(raw_path, lines):
                    findings.append(f"{finding.to_line()} [{finding.code}]")
            if findings:
                outcomes.append(
                    VerificationOutcome(
                        name="stub-check",
                        command=[],
                        ok=False,
                        returncode=1,
                        lines=findings[: self.max_lines],
                    )
                )

        if not self.allow_execution:
            return outcomes

        # 3. Static checks (tsc / ruff / cargo check).
        for name, command in self._suites(resolved):
            outcomes.append(await self._run(name, command))

        # 4. Targeted fast unit tests for changed logic.
        if self.run_targeted_tests:
            plan = self._matching_tests(resolved)
            if plan is not None:
                outcomes.append(await self._run(plan[0], plan[1], timeout=self.test_timeout))

        return outcomes


# -- DOM audit -------------------------------------------------------------


DOM_AUDIT_SCRIPT = """(() => {
  const main = document.querySelector('main');
  const style = main ? getComputedStyle(main) : null;
  const errors = (typeof window.__krythGetErrors === 'function')
    ? window.__krythGetErrors()
    : [];
  return {
    next_error_overlay: Boolean(
      document.querySelector('nextjs-portal, [data-nextjs-dialog], #nextjs-portal')
    ),
    has_main: Boolean(main),
    main_padding_left: style ? style.paddingLeft : null,
    main_padding_right: style ? style.paddingRight : null,
    scroll_width: document.documentElement
      ? Math.max(document.documentElement.scrollWidth, document.body ? document.body.scrollWidth : 0)
      : 0,
    inner_width: window.innerWidth || 0,
    console_errors: Array.isArray(errors) ? errors.slice(-10) : [],
    body_text: document.body ? document.body.innerText.slice(0, 400) : ''
  };
})()"""


def build_dom_audit_script() -> str:
    """The JS the preview channel should evaluate after a render."""
    return DOM_AUDIT_SCRIPT


@dataclass(frozen=True)
class DomAuditFinding:
    code: str
    message: str

    def to_line(self) -> str:
        return f"[{self.code}] {self.message}"


def _normalize_dom_payload(payload: Any) -> dict[str, Any]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return {}
    if not isinstance(payload, dict):
        return {}
    # The bridge wraps the evaluated value: {ok, value, console_errors, error}.
    value = payload.get("value")
    merged: dict[str, Any] = dict(value) if isinstance(value, dict) else {}
    for key in ("console_errors", "runtime_errors", "runtime_error", "error"):
        if key in payload and key not in merged:
            merged[key] = payload[key]
    for key, item in payload.items():
        merged.setdefault(key, item)
    return merged


def audit_dom_payload(payload: Any) -> list[DomAuditFinding]:
    """Turn a DOM audit payload into actionable findings."""
    data = _normalize_dom_payload(payload)
    if not data:
        return []

    findings: list[DomAuditFinding] = []

    if data.get("next_error_overlay") or data.get("nextjs_error_overlay"):
        findings.append(
            DomAuditFinding(
                "nextjs-error-overlay",
                "The page shows a Next.js error overlay (nextjs-portal / "
                "[data-nextjs-dialog]). Read the rendered error and fix its cause.",
            )
        )

    if data.get("has_main"):
        left = str(data.get("main_padding_left") or "")
        right = str(data.get("main_padding_right") or "")
        if left == "0px" or right == "0px":
            findings.append(
                DomAuditFinding(
                    "main-no-padding",
                    "`<main>` has zero horizontal padding "
                    f"(left={left or 'n/a'}, right={right or 'n/a'}). "
                    "Use `<main className=\"max-w-7xl mx-auto px-6 py-8\">`.",
                )
            )

    scroll_width = data.get("scroll_width")
    inner_width = data.get("inner_width")
    # Skip overflow checks when the preview pane is collapsed/hidden (e.g.
    # WebView2 reporting innerWidth=2 while the browser drawer is closed).
    if (
        isinstance(scroll_width, (int, float))
        and not isinstance(scroll_width, bool)
        and isinstance(inner_width, (int, float))
        and not isinstance(inner_width, bool)
        and inner_width >= 200
        and scroll_width > inner_width + 1
    ):
        findings.append(
            DomAuditFinding(
                "horizontal-overflow",
                f"Page scrolls horizontally (scrollWidth={int(scroll_width)} > "
                f"innerWidth={int(inner_width)}). Constrain wide grids/tables "
                "with `w-full max-w-full` and `overflow-x-auto`.",
            )
        )

    console_errors = data.get("console_errors")
    runtime_errors = data.get("runtime_errors")
    runtime_error = data.get("runtime_error") or data.get("error")
    collected: list[str] = []
    for block in (console_errors, runtime_errors):
        if isinstance(block, str) and block.strip():
            collected.append(block.strip())
        elif isinstance(block, (list, tuple)):
            collected.extend(str(item).strip() for item in block if str(item).strip())
    if isinstance(runtime_error, str) and runtime_error.strip():
        collected.append(f"runtime: {runtime_error.strip()}")
    if collected:
        findings.append(
            DomAuditFinding(
                "runtime-error",
                "The preview reported a JS runtime/console error: "
                + " | ".join(collected[:3])[:400],
            )
        )

    return findings


DomEvaluator = Callable[[str], Awaitable[Any]]


# -- turn completion gate --------------------------------------------------


@dataclass
class GateResult:
    blocked: bool
    feedback: str | None = None
    signature: str | None = None
    halted: bool = False
    checks: list[str] = field(default_factory=list)
    # Set when the gate itself crashed. The turn is not verified in that case,
    # and the caller must show this instead of treating the turn as clean.
    warning: str | None = None


class TurnCompletionGate:
    """Blocks turn completion while modified code fails its harness checks."""

    def __init__(
        self,
        cwd: Path | str,
        *,
        verifier: PostWriteVerifier | None = None,
        dom_evaluator: DomEvaluator | None = None,
        max_attempts: int = MAX_VERIFICATION_ATTEMPTS,
        max_lines: int = MAX_DIAGNOSTIC_LINES,
        allow_stubs: bool = False,
        check_orphans: bool = True,
        check_dom: bool = True,
    ) -> None:
        self.cwd = Path(cwd)
        self.verifier = verifier or PostWriteVerifier(cwd, max_lines=max_lines)
        self.dom_evaluator = dom_evaluator
        self.max_attempts = max_attempts
        self.max_lines = max_lines
        self.allow_stubs = allow_stubs
        self.check_orphans = check_orphans
        self.check_dom = check_dom
        self.attempts = 0
        self._signatures: set[str] = set()

    def reset(self) -> None:
        self.attempts = 0
        self._signatures.clear()

    def _feedback(self, header: str, lines: list[str]) -> str:
        body = "\n".join(lines[: self.max_lines])
        return (
            f"{header}\n\n{body}\n\n"
            "Fix these errors, then run the check again. Do not finish the turn "
            "while a compiler, linter, layout or placeholder error remains."
        )

    async def check(self, *, force_dom: bool = False) -> GateResult:
        dirty = dirty_code_files(self.cwd)
        created = created_files(self.cwd)
        findings: list[str] = []
        signatures: list[str] = []
        checks: list[str] = []

        outcomes = await self.verifier.verify(dirty, allow_stubs=self.allow_stubs)
        for outcome in outcomes:
            checks.append(outcome.name)
            if outcome.ok:
                continue
            if outcome.command:
                findings.append(f"{outcome.name} failed ({' '.join(outcome.command)}):")
            else:
                findings.append(f"{outcome.name} failed:")
            findings.extend(outcome.lines)
            signatures.append(f"{outcome.name}:{outcome.signature}")

        if self.check_orphans and created:
            for finding in find_orphaned_files(self.cwd, created):
                checks.append("orphan-check")
                findings.append(f"[orphaned-file] {finding.to_line()}")
                signatures.append(f"orphan:{finding.path}")

        if self.check_dom and self.dom_evaluator is not None and (dirty or force_dom):
            checks.append("dom-audit")
            payload: Any = None
            try:
                payload = await self.dom_evaluator(build_dom_audit_script())
            except Exception as exc:  # preview may be closed mid-turn
                payload = None
                findings.append(f"[dom-audit] skipped: {type(exc).__name__}")
            if payload is not None:
                for finding in audit_dom_payload(payload):
                    findings.append(finding.to_line())
                    signatures.append(f"dom:{finding.code}")

        if not signatures:
            skipped = any(line.startswith("[dom-audit]") for line in findings)
            if not skipped:
                clear_dirty_code_files(self.cwd)
                clear_added_lines(self.cwd)
            return GateResult(blocked=False, checks=checks)

        self.attempts += 1
        signature = hashlib.sha1("|".join(sorted(signatures)).encode()).hexdigest()
        repeated = signature in self._signatures
        self._signatures.add(signature)
        halted = repeated or self.attempts >= self.max_attempts

        result = GateResult(
            blocked=True,
            feedback=self._feedback(
                "Post-write verification failed. The turn cannot finish yet.",
                findings,
            ),
            signature=signature,
            halted=halted,
            checks=checks,
        )
        if halted:
            result.feedback = (
                f"{result.feedback}\n\n"
                + (
                    "Halted: the same failure repeated, so retrying without a new "
                    "approach would loop."
                    if repeated
                    else f"Halted after {self.attempts} verification attempts."
                )
            )
        return result


__all__ = [
    "DOM_AUDIT_SCRIPT",
    "DomAuditFinding",
    "GateResult",
    "MAX_DIAGNOSTIC_LINES",
    "MAX_VERIFICATION_ATTEMPTS",
    "PostWriteVerifier",
    "TurnCompletionGate",
    "VerificationOutcome",
    "audit_dom_payload",
    "build_dom_audit_script",
    "select_diagnostic_lines",
]
