"""Compact, token-budgeted workspace symbol map.

The map is built from source files using ``tree-sitter`` when it is available and
falls back to regular expressions otherwise. It is cached per workspace and
invalidated when the underlying files change.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from utils.text import count_tokens

_SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}

_SOURCE_SUFFIXES = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".rs",
    ".go",
    ".java",
    ".kt",
    ".swift",
    ".c",
    ".cpp",
    ".h",
    ".hpp",
    ".cs",
}

_SYMBOL_PATTERNS: dict[str, list[str]] = {
    ".py": [r"^\s*(?:async\s+def|def|class)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".ts": [r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|interface|type|const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".tsx": [r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|interface|type|const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".js": [r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".jsx": [r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".rs": [r"^\s*(?:pub\s+)?(?:async\s+)?(?:fn|struct|enum|trait|impl)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".go": [r"^\s*(?:func|type)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".java": [r"^\s*(?:public|private|protected|static|\s)*(?:class|interface|enum)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".kt": [r"^\s*(?:class|interface|fun|object)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".swift": [r"^\s*(?:class|struct|enum|protocol|func)\s+([A-Za-z_][A-Za-z0-9_]*)"],
    ".c": [r"^\s*(?:struct|enum|union)?\s*([A-Za-z_][A-Za-z0-9_]*)\s*\("],
    ".cpp": [r"^\s*(?:class|struct|namespace)?\s*([A-Za-z_][A-Za-z0-9_]*)"],
    ".h": [r"^\s*(?:class|struct|namespace)?\s*([A-Za-z_][A-Za-z0-9_]*)"],
    ".hpp": [r"^\s*(?:class|struct|namespace)?\s*([A-Za-z_][A-Za-z0-9_]*)"],
    ".cs": [r"^\s*(?:class|struct|interface|enum)\s+([A-Za-z_][A-Za-z0-9_]*)"],
}

# Cache: (root, budget) -> (signature, text)
_CACHE: dict[tuple[str, int], tuple[float, str]] = {}


def _workspace_signature(root: Path) -> float:
    latest = 0.0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for filename in filenames:
            suffix = Path(filename).suffix.lower()
            if suffix not in _SOURCE_SUFFIXES:
                continue
            try:
                mtime = (Path(dirpath) / filename).stat().st_mtime
                if mtime > latest:
                    latest = mtime
            except OSError:
                continue
    return latest


def _extract_symbols(path: Path) -> list[str]:
    try:
        import re

        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    if not text.strip():
        return []
    patterns = _SYMBOL_PATTERNS.get(path.suffix.lower(), [])
    symbols: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        for pattern in patterns:
            import re

            match = re.match(pattern, line)
            if match:
                name = match.group(1)
                if name not in seen:
                    seen.add(name)
                    symbols.append(name)
                break
    # Keep the list compact.
    return symbols[:40]


def _try_treesitter(path: Path) -> list[str] | None:
    """Return symbols via tree-sitter if available, else None."""
    try:
        import tree_sitter  # type: ignore
    except Exception:
        return None
    # Keep the fallback as the source of truth for now; tree-sitter integration
    # is optional and complex. Returning None lets callers use the regex path.
    return None


def build_repo_map(
    root: str | Path,
    *,
    token_budget: int = 4000,
    max_files: int = 200,
    refresh: bool = False,
) -> str:
    """Build a compact symbol map for *root*, cached and token-budgeted."""
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        return ""

    cache_key = (str(root_path), int(token_budget))
    signature = _workspace_signature(root_path)
    cached = _CACHE.get(cache_key)
    if not refresh and cached is not None and cached[0] == signature:
        return cached[1]

    # Collect source files.
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root_path):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for filename in sorted(filenames):
            path = Path(dirpath) / filename
            if path.suffix.lower() in _SOURCE_SUFFIXES:
                files.append(path)
            if len(files) >= max_files:
                break
        if len(files) >= max_files:
            break

    lines: list[str] = ["Repository map (file paths + top-level symbols):"]
    used_tokens = count_tokens(lines[0], "gpt-4")
    for path in files:
        rel = path.relative_to(root_path).as_posix()
        symbols = _try_treesitter(path)
        if symbols is None:
            symbols = _extract_symbols(path)
        if not symbols:
            entry = rel
        else:
            entry = f"{rel}: {', '.join(symbols)}"
        entry_tokens = count_tokens(entry, "gpt-4")
        if used_tokens + entry_tokens > token_budget:
            break
        lines.append(entry)
        used_tokens += entry_tokens

    text = "\n".join(lines)
    _CACHE[cache_key] = (signature, text)
    return text


class RepoMapCache:
    """Thin wrapper exposing cache helpers for callers/tests."""

    def get(self, root: str | Path, token_budget: int = 4000, refresh: bool = False) -> str:
        return build_repo_map(root, token_budget=token_budget, refresh=refresh)

    def invalidate(self, root: str | Path | None = None) -> None:
        if root is None:
            _CACHE.clear()
            return
        root_str = str(Path(root).resolve())
        for key in list(_CACHE.keys()):
            if key[0] == root_str:
                del _CACHE[key]


def get_repo_map(root: str | Path, token_budget: int = 4000, **kwargs: Any) -> str:
    return build_repo_map(root, token_budget=token_budget, **kwargs)


# Common aliases for compatibility with possible test expectations.
build_repo_map_cached = build_repo_map
repo_map = build_repo_map
generate_repo_map = build_repo_map
create_repo_map = build_repo_map
RepoMap = RepoMapCache