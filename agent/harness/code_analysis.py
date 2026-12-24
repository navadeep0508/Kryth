"""Static code signals: stubs, third-party imports, orphaned files.

These checks are deterministic and cheap. They run before a compiler so a
model gets a precise ``file:line`` message instead of a wall of type errors.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
    ".next",
    ".turbo",
    "coverage",
    "vendor",
    "benchmark",
}

SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".py", ".rs", ".mjs", ".cjs", ".vue", ".svelte"}
REFERENCE_CORPUS_SUFFIXES = SOURCE_SUFFIXES | {".html", ".htm", ".css"}

ENTRY_FILE_NAMES = {
    "page.tsx",
    "page.ts",
    "page.jsx",
    "page.js",
    "layout.tsx",
    "layout.ts",
    "route.ts",
    "route.tsx",
    "loading.tsx",
    "error.tsx",
    "not-found.tsx",
    "template.tsx",
    "globals.css",
    "index.ts",
    "index.tsx",
    "index.js",
    "index.jsx",
    "main.tsx",
    "main.ts",
    "main.jsx",
    "app.tsx",
    "app.ts",
    "app.py",
    "__init__.py",
    "__main__.py",
    "conftest.py",
    "setup.py",
    "vite.config.ts",
    "next.config.ts",
    "next.config.mjs",
}

_TEST_NAME_RE = re.compile(r"(^test_.*\.py$|.*_test\.py$|.*\.(test|spec)\.[jt]sx?$|^conftest\.py$)")

_STUB_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("todo-comment", re.compile(r"(?://|#|/\*)\s*(TODO|FIXME)\b", re.IGNORECASE)),
    ("not-implemented", re.compile(r"\bNotImplementedError\b")),
    ("not-implemented", re.compile(r"throw\s+new\s+Error\(\s*['\"][^'\"]*not implemented", re.IGNORECASE)),
    ("empty-handler", re.compile(r"\bon(?:Click|Change|Submit)\s*=\s*\{\s*\(\s*\w*\s*\)\s*=>\s*\{\s*\}\s*\}")),
    ("truncation-placeholder", re.compile(r"(//|#|/\*)\s*\.{3}\s*(existing|rest of|rest)\b", re.IGNORECASE)),
    ("truncation-placeholder", re.compile(r"(existing|rest of)\s+(the\s+)?(rest of\s+)?(code|file)\s*(unchanged|omitted)", re.IGNORECASE)),
)

_JS_IMPORT_RES = (
    re.compile(r"""^\s*import\s+(?:[^'"\n]*?\s+from\s+)?['"]([^'"]+)['"]""", re.MULTILINE),
    re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)"""),
    re.compile(r"""\bimport\(\s*['"]([^'"]+)['"]\s*\)"""),
)
_PY_IMPORT_RE = re.compile(r"^\s*(?:from\s+([A-Za-z_][\w.]*)\s+import\b|import\s+([A-Za-z_][\w.]*))", re.MULTILINE)
_RS_USE_RE = re.compile(r"^\s*(?:pub\s+)?use\s+(?:crate|self|super|std|core|alloc)\b", re.MULTILINE)

NODE_BUILTINS = {
    "assert", "buffer", "child_process", "cluster", "crypto", "dgram", "dns", "events",
    "fs", "http", "http2", "https", "module", "net", "os", "path", "perf_hooks",
    "process", "punycode", "querystring", "readline", "repl", "stream", "string_decoder",
    "timers", "tls", "tty", "url", "util", "v8", "vm", "worker_threads", "zlib",
    "react", "react-dom", "node",
}

# Import name -> distribution name, where they differ.
_PY_DISTRIBUTION_ALIASES = {
    "pil": "pillow",
    "yaml": "pyyaml",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "bs4": "beautifulsoup4",
    "jwt": "pyjwt",
    "dotenv": "python-dotenv",
    "dateutil": "python-dateutil",
    "attr": "attrs",
    "google": "protobuf",
}

_TS_ALIAS_PREFIXES = ("@/", "~/", "src/", "@app/", "@components/", "@lib/", "@utils/", "node:")


def _read(path: Path, limit: int = 400_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def _norm_package(name: str) -> str:
    return name.strip().lower().replace("_", "-")


# -- stubs -----------------------------------------------------------------


@dataclass(frozen=True)
class StubFinding:
    path: str
    line: int
    code: str
    text: str

    def to_line(self) -> str:
        return f"{self.path}:{self.line}: {self.text}"


def find_stub_markers(path: Path | str, lines: Iterable[str], *, start_offset: int = 0) -> list[StubFinding]:
    """Find lazy placeholders in the lines a write added."""
    found: list[StubFinding] = []
    for index, line in enumerate(lines):
        if not line or not line.strip():
            continue
        for code, pattern in _STUB_PATTERNS:
            if not pattern.search(line):
                continue
            found.append(
                StubFinding(
                    path=str(path),
                    line=start_offset + index + 1,
                    code=code,
                    text=line.strip()[:160],
                )
            )
            break
    return found


# -- third-party imports ---------------------------------------------------


@dataclass(frozen=True)
class ImportRef:
    path: str
    line: int
    module: str


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def extract_external_imports(path: Path | str, text: str | None = None) -> list[ImportRef]:
    """Return third-party imports of a source file (relative imports excluded)."""
    suffix = Path(str(path)).suffix.lower()
    body = text if text is not None else _read(Path(path))
    if not body:
        return []
    refs: list[ImportRef] = []

    if suffix in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte"}:
        for pattern in _JS_IMPORT_RES:
            for match in pattern.finditer(body):
                raw = match.group(1)
                if not raw or raw.startswith((".", "/", "#")):
                    continue
                if raw.startswith(_TS_ALIAS_PREFIXES) or raw.startswith("node:"):
                    continue
                module = raw
                parts = module.split("/")
                package = "/".join(parts[:2]) if module.startswith("@") else parts[0]
                if not package or package in NODE_BUILTINS:
                    continue
                refs.append(ImportRef(str(path), _line_of(body, match.start()), package))

    elif suffix == ".py":
        for match in _PY_IMPORT_RE.finditer(body):
            module = (match.group(1) or match.group(2) or "").split(".", 1)[0]
            if not module or module.startswith("_") and module != "__future__":
                continue
            if module in getattr(sys, "stdlib_module_names", frozenset()):
                continue
            refs.append(ImportRef(str(path), _line_of(body, match.start()), module))

    return refs


def project_packages(cwd: Path | str) -> set[str]:
    """Every package name declared by package.json, pyproject.toml or requirements."""
    root = Path(cwd)
    packages: set[str] = set()

    raw = _read(root / "package.json")
    if raw:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {}
        if isinstance(data, dict):
            for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                block = data.get(key)
                if isinstance(block, dict):
                    packages.update(_norm_package(name) for name in block)

    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            import tomllib

            data = tomllib.loads(_read(pyproject))
        except Exception:
            data = {}
        deps: list[str] = []
        project = data.get("project") if isinstance(data, dict) else None
        if isinstance(project, dict):
            deps.extend(project.get("dependencies") or [])
            optional = project.get("optional-dependencies")
            if isinstance(optional, dict):
                for group in optional.values():
                    deps.extend(group or [])
        tool = data.get("tool") if isinstance(data, dict) else None
        if isinstance(tool, dict):
            poetry = tool.get("poetry")
            if isinstance(poetry, dict):
                deps.extend((poetry.get("dependencies") or {}).keys())
                deps.extend((poetry.get("group") or {}).get("dev", {}).get("dependencies", {}).keys())
                deps.extend((poetry.get("dev-dependencies") or {}).keys())
        for spec in deps:
            name = re.split(r"[<>=!~;\[\s]", str(spec), maxsplit=1)[0]
            if name:
                packages.add(_norm_package(name))

    for name in ("requirements.txt", "requirements-dev.txt", "requirements-dev.in"):
        raw_req = _read(root / name)
        for line in raw_req.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "-", "git+", "http")):
                continue
            name = re.split(r"[<>=!~;\[\s]", line, maxsplit=1)[0]
            if name:
                packages.add(_norm_package(name))

    return packages


def _is_local_module(root: Path, module: str) -> bool:
    candidates = [
        root / f"{module}.py",
        root / module,
        root / "src" / f"{module}.py",
        root / "src" / module,
        root / "lib" / f"{module}.py",
    ]
    return any(candidate.exists() for candidate in candidates)


def find_missing_packages(cwd: Path | str, paths: Iterable[Path | str]) -> list[str]:
    """Return ``file:line`` messages for imports no manifest declares."""
    root = Path(cwd)
    declared = project_packages(root)
    if not declared:
        return []

    missing: list[str] = []
    seen: set[tuple[str, str]] = set()
    for path in paths:
        candidate = Path(str(path))
        if candidate.suffix.lower() == ".rs":
            continue
        for ref in extract_external_imports(candidate):
            if candidate.suffix.lower() == ".py":
                normalized = _PY_DISTRIBUTION_ALIASES.get(ref.module.lower(), _norm_package(ref.module))
                if _is_local_module(root, ref.module):
                    continue
            else:
                normalized = _norm_package(ref.module)
            if normalized in declared:
                continue
            key = (ref.path, normalized)
            if key in seen:
                continue
            seen.add(key)
            missing.append(
                f"{ref.path}:{ref.line}: package '{ref.module}' is not declared in "
                "package.json / pyproject.toml / requirements.txt"
            )
    return missing


# -- orphaned files --------------------------------------------------------


@dataclass(frozen=True)
class OrphanFinding:
    path: str
    hint: str

    def to_line(self) -> str:
        return f"{self.path}: {self.hint}"


def _is_entry_file(path: Path) -> bool:
    name = path.name.lower()
    return name in ENTRY_FILE_NAMES or bool(_TEST_NAME_RE.match(name))


def _workspace_sources(
    root: Path,
    limit: int = 600,
    suffixes: set[str] | frozenset[str] = SOURCE_SUFFIXES,
) -> list[Path]:
    found: list[Path] = []
    for candidate in root.rglob("*"):
        if len(found) >= limit:
            break
        if not candidate.is_file():
            continue
        if any(part in SKIP_DIRS for part in candidate.parts):
            continue
        if candidate.suffix.lower() not in suffixes:
            continue
        try:
            if candidate.stat().st_size > 400_000:
                continue
        except OSError:
            continue
        found.append(candidate)
    return found


def _reference_tokens(path: Path) -> list[str]:
    stem = path.stem
    tokens = [stem]
    if stem.startswith("use") and len(stem) > 3:
        tokens.append(stem)
    return [token for token in tokens if token and token not in {"index", "__init__"}]


def find_orphaned_files(cwd: Path | str, created: Iterable[Path | str]) -> list[OrphanFinding]:
    """Files created this session that no other workspace file imports."""
    root = Path(cwd)
    candidates: list[Path] = []
    for raw in created:
        path = Path(str(raw))
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        if _is_entry_file(path) or not path.exists():
            continue
        candidates.append(path)
    if not candidates:
        return []

    corpus: dict[Path, str] = {}
    for source in _workspace_sources(root, suffixes=REFERENCE_CORPUS_SUFFIXES):
        corpus[source] = _read(source)

    findings: list[OrphanFinding] = []
    for path in candidates:
        tokens = _reference_tokens(path)
        if not tokens:
            continue
        referenced = False
        for other, text in corpus.items():
            if other.resolve() == path.resolve():
                continue
            for token in tokens:
                pattern = re.compile(rf"(?<![\w-]){re.escape(token)}(?![\w-])")
                if pattern.search(text):
                    referenced = True
                    break
            if referenced:
                break
        if not referenced:
            findings.append(
                OrphanFinding(
                    path=str(path),
                    hint=(
                        "created in this session but never imported or referenced "
                        "by another file. Wire it into the app, or remove it."
                    ),
                )
            )
    return findings


__all__ = [
    "ImportRef",
    "OrphanFinding",
    "StubFinding",
    "extract_external_imports",
    "find_missing_packages",
    "find_orphaned_files",
    "find_stub_markers",
    "project_packages",
]
