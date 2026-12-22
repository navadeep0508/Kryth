import asyncio
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from pydantic import BaseModel, Field

from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from utils.paths import is_binary_file


DEFAULT_EXCLUDED_DIRS = frozenset(
    {
        "node_modules",
        "target",
        ".git",
        "dist",
        "build",
        ".next",
        "coverage",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".tox",
        ".nox",
        ".hypothesis",
        ".vite",
        ".turbo",
        ".parcel-cache",
        ".svelte-kit",
        ".gradle",
        ".idea",
        ".cache",
        ".eggs",
        "htmlcov",
        "site-packages",
    }
)


class GrepParams(BaseModel):

    pattern: str = Field(
        ...,
        description='Regular expression pattern to search for.'
    )

    path: str = Field(
        '.',
        description='File or Directory path to search in (default: current directory)'
    )

    case_insensitive: bool = Field(
        False,
        description="Case-insensitive search (default: false)"
    )

    timeout: float = Field(
        30.0,
        description="Maximum seconds to spend searching before returning partial results."
    )

    recursive: bool = Field(
        True,
        description="Search subdirectories when path is a directory (default: true)."
    )

    max_results: int = Field(
        1000,
        description="Maximum number of matching lines to return."
    )

    max_files: int = Field(
        500,
        description="Maximum number of files to inspect."
    )

    glob: str | None = Field(
        None,
        description="Optional glob filter, for example '*.py' or 'src/**/*.ts'."
    )

    extensions: list[str] | None = Field(
        None,
        description="Optional file extensions to search, for example ['py', 'ts']."
    )

    fixed_text: bool = Field(
        False,
        description="Search for exact literal text instead of a regular expression."
    )

    context_before: int = Field(
        0,
        description="Number of matching context lines to include before each match."
    )

    context_after: int = Field(
        0,
        description="Number of matching context lines to include after each match."
    )

    include_hidden: bool = Field(
        False,
        description="Include hidden files and directories."
    )


class GrepTool(Tool):
    name = 'grep'
    description = 'Searching for a regex pattern in the file content and will return the matching lines with file paths and line numbers.'
    kind = ToolKind.READ
    schema = GrepParams

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = GrepParams(**invocation.params)

        search_path = invocation.resolve_path(params.path)

        exists = await asyncio.to_thread(search_path.exists)
        if not exists:
            return ToolResult.error_result(
                f'Path does not exist: {search_path}'
            )
        try:
            flags = re.IGNORECASE if params.case_insensitive else 0
            regex_source = re.escape(params.pattern) if params.fixed_text else params.pattern
            pattern = re.compile(regex_source, flags)
        except re.error as e:
            return ToolResult.error_result(
                f'Invalid regex pattern: {e}'
            )

        timeout = max(0.1, float(params.timeout or 30.0))
        max_results = max(1, int(params.max_results or 1000))
        max_files = max(1, int(params.max_files or 500))
        context_before = max(0, min(20, int(params.context_before or 0)))
        context_after = max(0, min(20, int(params.context_after or 0)))
        is_file = await asyncio.to_thread(search_path.is_file)
        # If the caller explicitly points inside an excluded directory, do not
        # override that explicit scope with default excludes.
        explicit_excluded = any(part in DEFAULT_EXCLUDED_DIRS for part in search_path.parts)
        excluded_dirs = sorted(DEFAULT_EXCLUDED_DIRS) if not is_file and not explicit_excluded else []

        cancel_event = getattr(invocation, "cancel_event", None)
        stopped = threading.Event()

        def _cancel_requested() -> bool:
            if stopped.is_set():
                return True
            if cancel_event is None:
                return False
            try:
                checker = getattr(cancel_event, "is_set", None)
                return bool(checker()) if callable(checker) else False
            except Exception:
                return False

        def _run_rg() -> tuple[list[str], int, int, bool, bool, str, bool]:
            started = time.monotonic()
            rg = shutil.which("rg")
            if not rg:
                return [], 0, 0, False, False, "rg-not-found", False

            cmd = [rg, "--color", "never", "--line-number", "--no-heading"]
            if not params.recursive:
                cmd.extend(["--max-depth", "1"])
            if params.case_insensitive:
                cmd.append("--ignore-case")
            if params.fixed_text:
                cmd.append("--fixed-strings")
            if params.include_hidden:
                cmd.append("--hidden")
            if not is_file:
                for directory in excluded_dirs:
                    escaped = re.escape(directory)
                    cmd.extend(["--glob", f"!**/{escaped}/**"])
                    cmd.extend(["--glob", f"!{escaped}/**"])
                cmd.extend(["--glob", "!*.egg-info/**"])
            if params.glob:
                cmd.extend(["--glob", params.glob])
            for extension in params.extensions or []:
                ext = extension.strip().lstrip(".")
                if ext:
                    cmd.extend(["--glob", f"*.{ext}"])
            if context_before:
                cmd.extend(["--before-context", str(context_before)])
            if context_after:
                cmd.extend(["--after-context", str(context_after)])
            cmd.extend(["--max-count", str(max_results)])
            cmd.append(params.pattern)
            cmd.append(str(search_path))

            stdout_chunks: list[str] = []
            stderr_chunks: list[str] = []
            proc = subprocess.Popen(
                cmd,
                cwd=str(invocation.cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

            def _drain(stream, bucket: list[str]) -> None:
                try:
                    if stream is not None:
                        for chunk in iter(stream.readline, ""):
                            bucket.append(chunk)
                except Exception:
                    pass
                finally:
                    try:
                        if stream is not None:
                            stream.close()
                    except Exception:
                        pass

            t_out = threading.Thread(target=_drain, args=(proc.stdout, stdout_chunks), daemon=True)
            t_err = threading.Thread(target=_drain, args=(proc.stderr, stderr_chunks), daemon=True)
            t_out.start()
            t_err.start()

            timed_out = False
            cancelled = False
            deadline = started + timeout
            while proc.poll() is None:
                if _cancel_requested():
                    cancelled = True
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                time.sleep(0.02)
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=0.5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=1.0)
                    except Exception:
                        pass
            t_out.join(timeout=1.0)
            t_err.join(timeout=1.0)

            stdout = "".join(stdout_chunks)
            stderr = "".join(stderr_chunks)
            lines = stdout.splitlines() if stdout else []
            matches = sum(1 for line in lines if re.match(r"^.*?:\d+:", line))
            cap_lines = max_results * (context_before + context_after + 1)
            if cancelled:
                return lines[:cap_lines], matches, 0, False, False, "cancelled", True
            if timed_out:
                return lines[:cap_lines], matches, 0, True, True, "timeout", False
            if proc.returncode not in (0, 1):
                msg = stderr.strip() or "ripgrep failed"
                return [f"Search error: {msg}"], 0, 0, False, False, "error", False
            return lines[:cap_lines], matches, 0, False, matches >= max_results, "ok", False

        def _run_python() -> tuple[list[str], int, int, bool, bool, str, bool]:
            started = time.monotonic()
            timed_out = False
            result_cap_reached = False
            cancelled = False

            if is_file:
                files = [search_path]
            else:
                files = self._find_files(
                    search_path,
                    recursive=params.recursive,
                    max_files=max_files,
                    glob_filter=params.glob,
                    extensions=params.extensions,
                    include_hidden=params.include_hidden,
                    excluded_dirs=set(excluded_dirs),
                )

            output_lines: list[str] = []
            matches = 0
            files_searched = 0

            for file_path in files:
                if _cancel_requested():
                    cancelled = True
                    break
                if time.monotonic() - started >= timeout:
                    timed_out = True
                    break
                if matches >= max_results:
                    result_cap_reached = True
                    break

                files_searched += 1
                try:
                    content = file_path.read_text(encoding='utf-8')
                except Exception:
                    continue

                lines = content.splitlines()
                file_matches = False

                for i, line in enumerate(lines, start=1):
                    if _cancel_requested():
                        cancelled = True
                        break
                    if time.monotonic() - started >= timeout:
                        timed_out = True
                        break
                    if matches >= max_results:
                        result_cap_reached = True
                        break
                    if pattern.search(line):
                        matches += 1
                        if not file_matches:
                            try:
                                relative_path = file_path.relative_to(invocation.cwd)
                            except Exception:
                                relative_path = file_path
                            output_lines.append(f'┈┈ {relative_path} ┈┈')
                            file_matches = True

                        start = max(0, i - 1 - context_before)
                        end = min(len(lines), i + context_after)
                        if not file_matches:
                            for context_line in range(start, i - 1):
                                output_lines.append(f"{context_line + 1}:{lines[context_line]}")
                        output_lines.append(f"{i}:{line}")
                        for context_line in range(i, end):
                            output_lines.append(f"{context_line + 1}:{lines[context_line]}")

                if cancelled or timed_out or result_cap_reached:
                    if file_matches:
                        output_lines.append("")
                    break

                if file_matches:
                    output_lines.append("")

            if cancelled:
                return output_lines, matches, files_searched, False, False, "cancelled", True
            return output_lines, matches, files_searched, timed_out, result_cap_reached, "ok", False

        started = time.monotonic()

        def _run_grep() -> tuple[list[str], int, int, bool, bool, str, bool]:
            result = _run_rg()
            if result[5] == "rg-not-found":
                return _run_python()
            return result

        try:
            output_lines, matches, files_searched, timed_out, result_cap_reached, status, cancelled = (
                await asyncio.to_thread(_run_grep)
            )
        except asyncio.CancelledError:
            stopped.set()
            return ToolResult.error_result(
                "Search cancelled.",
                metadata={
                    'path': str(search_path),
                    'cancelled': True,
                    'timed_out': False,
                    'partial': True,
                    'timeout_seconds': timeout,
                },
            )

        elapsed_ms = int((time.monotonic() - started) * 1000)
        if cancelled:
            return ToolResult.error_result(
                "Search cancelled.",
                output="\n".join(output_lines),
                metadata={
                    'path': str(search_path),
                    'scope': str(search_path),
                    'cancelled': True,
                    'timed_out': False,
                    'partial': bool(output_lines),
                    'matches': matches,
                    'files_searched': files_searched,
                    'timeout_seconds': timeout,
                    'elapsed_ms': elapsed_ms,
                },
            )

        header = ""
        if timed_out:
            header = (
                f"Partial results (search timed out after {timeout:g}s in {search_path}; "
                "generated/cache directories are excluded by default). "
                "Narrow the path, add glob/extensions filters, or raise max_results.\n"
            )
        elif result_cap_reached:
            header = f"Partial results (stopped after {max_results} matches).\n"

        metadata = {
            'path': str(search_path),
            'scope': str(search_path),
            'matches': matches,
            'files_searched': files_searched,
            'timed_out': timed_out,
            'cancelled': False,
            'partial': timed_out or result_cap_reached,
            'timeout_seconds': timeout,
            'elapsed_ms': elapsed_ms,
            'excluded_dirs': excluded_dirs,
            'status': status,
        }
        if timed_out:
            metadata['diagnostic'] = (
                "Search deadline reached. Generated/cache directories are excluded; "
                "use a narrower path or glob/extensions filter for targeted searches."
            )
        if not output_lines:
            message = f'No matches found for pattern: "{params.pattern}"'
            if timed_out:
                message = f"Search timed out after {timeout:g}s with no matches: \"{params.pattern}\""
            return ToolResult.success_result(
                header + message,
                metadata=metadata,
            )

        return ToolResult.success_result(
            header + '\n'.join(output_lines),
            metadata=metadata,
        )

    def _find_files(
        self,
        search_path: Path,
        recursive: bool = True,
        max_files: int = 500,
        glob_filter: str | None = None,
        extensions: list[str] | None = None,
        include_hidden: bool = False,
        excluded_dirs: set[str] | None = None,
    ) -> list[Path]:

        files = []
        excluded = excluded_dirs if excluded_dirs is not None else set(DEFAULT_EXCLUDED_DIRS)

        if not recursive:
            for entry in search_path.iterdir():
                if entry.is_file() and (include_hidden or not entry.name.startswith('.')):
                    if not is_binary_file(entry):
                        if extensions and entry.suffix.lstrip(".").lower() not in {str(e).lstrip(".").lower() for e in extensions}:
                            continue
                        if glob_filter:
                            try:
                                if not entry.match(glob_filter):
                                    continue
                            except Exception:
                                continue
                        files.append(entry)
                        if len(files) >= max_files:
                            break
            return files

        for root, dirs, filenames in os.walk(search_path):
            dirs[:] = [
                d
                for d in dirs
                if d not in excluded
                and not d.endswith(".egg-info")
                and (include_hidden or not d.startswith('.'))
            ]
            for filename in filenames:
                if not include_hidden and filename.startswith('.'):
                    continue
                if filename.endswith((".pyc", ".pyo")):
                    continue
                if extensions and Path(filename).suffix.lstrip(".").lower() not in {
                    str(e).lstrip(".").lower() for e in extensions
                }:
                    continue
                if glob_filter:
                    file_path = Path(root) / filename
                    try:
                        if not file_path.match(glob_filter):
                            continue
                    except Exception:
                        continue
                file_path = Path(root) / filename
                if is_binary_file(file_path):
                    continue
                files.append(file_path)
                if len(files) >= max_files:
                    return files
        return files
