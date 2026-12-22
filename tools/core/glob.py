import asyncio
import fnmatch
import os
import re
from pathlib import Path, PurePosixPath

from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from pydantic import BaseModel, Field

from utils.paths import is_binary_file

MAX_GLOB_RESULTS = 1000

DEFAULT_IGNORED_DIRS = frozenset({
    'node_modules',
    '__pycache__',
    '.git',
    '.venv',
    'venv',
    'target',
    'dist',
    'build',
    '.next',
    '.turbo',
    '.pytest_cache',
    '.mypy_cache',
    '.ruff_cache',
})


def _expand_braces(pattern: str) -> list[str]:
    """Expand `{a,b,c}` brace groups (including nested) into flat glob patterns."""
    match = re.search(r'\{([^{}]+)\}', pattern)
    if not match:
        return [pattern]
    prefix = pattern[:match.start()]
    suffix = pattern[match.end():]
    results: list[str] = []
    seen: set[str] = set()
    for alt in match.group(1).split(','):
        for expanded in _expand_braces(f"{prefix}{alt.strip()}{suffix}"):
            if expanded not in seen:
                seen.add(expanded)
                results.append(expanded)
    return results


def _explicitly_targets_ignored(pattern: str) -> set[str]:
    """Return any ignored dir names that the caller explicitly named in the pattern."""
    parts = {seg for seg in re.split(r'[\\/]+', pattern) if seg}
    return parts & DEFAULT_IGNORED_DIRS


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Convert a POSIX glob pattern supporting `**` into a compiled regex."""
    norm = pattern.replace('\\', '/').lstrip('./')
    if not norm:
        norm = '**/*'
    i = 0
    n = len(norm)
    regex_parts: list[str] = ['^']
    while i < n:
        c = norm[i]
        if c == '*':
            if i + 1 < n and norm[i + 1] == '*':
                if i + 2 < n and norm[i + 2] == '/':
                    regex_parts.append('(?:.*/)?')
                    i += 3
                    continue
                regex_parts.append('.*')
                i += 2
                continue
            regex_parts.append('[^/]*')
            i += 1
        elif c == '?':
            regex_parts.append('[^/]')
            i += 1
        elif c == '[':
            j = i + 1
            if j < n and norm[j] == '!':
                j += 1
            if j < n and norm[j] == ']':
                j += 1
            while j < n and norm[j] != ']':
                j += 1
            if j >= n:
                regex_parts.append(re.escape(c))
                i += 1
            else:
                stuff = norm[i + 1:j].replace('\\', '\\\\')
                if stuff.startswith('!'):
                    stuff = '^' + stuff[1:]
                elif stuff.startswith('^'):
                    stuff = '\\' + stuff
                regex_parts.append(f'[{stuff}]')
                i = j + 1
        else:
            regex_parts.append(re.escape(c))
            i += 1
    regex_parts.append('$')
    return re.compile(''.join(regex_parts))


def _collect_glob_matches(search_path: Path, pattern: str, cwd: Path) -> tuple[list[str], int, bool]:
    """Run filesystem globbing in a worker thread with brace expansion & noise filtering."""
    expanded_patterns = _expand_braces(pattern)
    explicit_ignored = set()
    for pat in expanded_patterns:
        explicit_ignored |= _explicitly_targets_ignored(pat)
    pruned_dirs = DEFAULT_IGNORED_DIRS - explicit_ignored

    compiled = [_glob_to_regex(pat) for pat in expanded_patterns]
    output_lines: list[str] = []
    seen_paths: set[Path] = set()
    match_count = 0
    truncated = False

    # If the user passed a search_path that is itself inside an ignored dir, allow walking it
    for root, dirs, filenames in os.walk(search_path):
        dirs[:] = sorted(d for d in dirs if d not in pruned_dirs)
        root_path = Path(root)
        for filename in sorted(filenames):
            file_path = root_path / filename
            try:
                rel_to_search = file_path.relative_to(search_path).as_posix()
            except ValueError:
                rel_to_search = filename
            if not any(rx.match(rel_to_search) for rx in compiled):
                continue
            if file_path in seen_paths:
                continue
            seen_paths.add(file_path)
            match_count += 1
            if match_count > MAX_GLOB_RESULTS:
                truncated = True
                break
            try:
                relative_path = file_path.relative_to(cwd)
            except Exception:
                relative_path = file_path
            output_lines.append(str(relative_path))
        if truncated:
            break

    return output_lines, match_count, truncated

class GlobParams(BaseModel):

    pattern: str = Field(
        ...,
        description='Glob pattern to match for.'
    )

    path: str = Field(
        '.',
        description='Directory path to search in (default: current directory)'
    )

class GlobTool(Tool):
    name = 'glob'
    description = 'Find files matching a glob pattern. Supports ** for recursive search and matching.'
    kind = ToolKind.READ
    schema = GlobParams # type: ignore

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = GlobParams(**invocation.params)

        search_path = invocation.resolve_path(params.path)

        exists_dir = await asyncio.to_thread(
            lambda: search_path.exists() and search_path.is_dir()
        )
        if not exists_dir:
            return ToolResult.error_result(
                f'Directory does not exist: {search_path}'
            )
        try:
            output_lines, match_count, truncated = await asyncio.to_thread(
                _collect_glob_matches,
                search_path,
                params.pattern,
                invocation.cwd,
            )
        except Exception as e:
            return ToolResult.error_result(
                f'Error searching: {e}'
        )

        if truncated:
            output_lines.append(f"...(limited to {MAX_GLOB_RESULTS} results)")
        return ToolResult.success_result(
            '\n'.join(output_lines),
            metadata = {
                'path': str(search_path),
                'matches': min(match_count, MAX_GLOB_RESULTS),
                'truncated': truncated,
            }
        )
    
    def _find_files(self, search_path: Path) -> list[Path]:

        files = []
        
        for root, dirs, filenames in os.walk(search_path):
            dirs[:] = [
                d for d in dirs if d not in 
            {
                'node_modules',
                '__pycache__',
                '.git',
                '.venv',
                'venv',
            }
        ]
            for filename in filenames:
                if filename.startswith('.'):
                    continue
                
                file_path = Path(root) / filename
                if not is_binary_file(file_path):
                    files.append(file_path)
                    if len(files) >= 500:
                        return files
        
        return files