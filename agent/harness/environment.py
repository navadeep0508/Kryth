"""Pre-write project fingerprinting.

Before the first file write in a workspace the harness reads the project
manifest and the global stylesheet, then injects a short
``<project_environment>`` block into the model context. This stops the two
most common layout breakages:

- a Tailwind v4 project receiving a v3 ``@tailwind base;`` reset, and
- unlayered ``* { margin: 0; padding: 0; }`` rules in a v4 ``globals.css``.

Detection is content based, never model-name or filename-guess based.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from agent.harness.session_state import get_session_state

_PROTECTED_EXACT = {
    "package.json": "package.json",
    "tsconfig.json": "tsconfig.json",
    "globals.css": "globals.css",
}
_PROTECTED_PREFIXES = (
    ("next.config", "next.config"),
    ("tailwind.config", "tailwind.config"),
    ("postcss.config", "postcss.config"),
)

_STYLE_CANDIDATES = (
    "app/globals.css",
    "src/app/globals.css",
    "styles/globals.css",
    "src/styles/globals.css",
    "src/index.css",
    "app/globals.scss",
)

_TAILWIND_V4_IMPORT = re.compile(
    r"""@import\s+['"]tailwindcss['"]""", re.IGNORECASE
)
_TAILWIND_V3_DIRECTIVE = re.compile(r"@tailwind\s+(base|components|utilities)")
_UNLAYERED_RESET = re.compile(
    r"(?m)^\s*\*\s*(?:,\s*\*::?before\s*,\s*\*::?after\s*)?\{[^}]*margin\s*:\s*0",
)


def protected_file_kind(path: Path | str) -> str | None:
    """Return the protected kind of a config/style file, or None."""
    name = Path(str(path)).name.lower()
    if name in _PROTECTED_EXACT:
        return _PROTECTED_EXACT[name]
    for prefix, kind in _PROTECTED_PREFIXES:
        if name.startswith(prefix):
            return kind
    return None


def is_protected_file(path: Path | str) -> bool:
    return protected_file_kind(path) is not None


CORE_NODE_PACKAGES = (
    "next",
    "react",
    "react-dom",
    "tailwindcss",
    "zod",
    "typescript",
    "lucide-react",
    "framer-motion",
    "@tanstack/react-query",
    "prisma",
    "drizzle-orm",
)

CORE_PYTHON_PACKAGES = (
    "fastapi",
    "pydantic",
    "sqlalchemy",
    "httpx",
    "uvicorn",
    "django",
    "flask",
    "pytest",
    "ruff",
    "numpy",
    "pandas",
)


def _declared_versions(package: dict, root: Path) -> dict[str, str]:
    """Exact declared versions of the core packages, from every manifest."""
    versions: dict[str, str] = {}
    if isinstance(package, dict):
        for key in ("dependencies", "devDependencies", "peerDependencies"):
            block = package.get(key)
            if not isinstance(block, dict):
                continue
            for name in CORE_NODE_PACKAGES:
                value = block.get(name)
                if isinstance(value, str) and name not in versions:
                    versions[name] = value

    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            import tomllib

            data = tomllib.loads(_read_text(pyproject, limit=100_000))
        except Exception:
            data = {}
        project = data.get("project") if isinstance(data, dict) else None
        specs: list[str] = []
        if isinstance(project, dict):
            specs.extend(project.get("dependencies") or [])
            optional = project.get("optional-dependencies")
            if isinstance(optional, dict):
                for group in optional.values():
                    specs.extend(group or [])
        for spec in specs:
            match = re.match(r"\s*([A-Za-z0-9_.-]+)\s*(.*)", str(spec))
            if not match:
                continue
            name = match.group(1).lower().replace("_", "-")
            if name in CORE_PYTHON_PACKAGES and name not in versions:
                versions[name] = (match.group(2) or "installed").strip() or "installed"

    for name in ("requirements.txt", "requirements-dev.txt"):
        content = _read_text(root / name, limit=100_000)
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "-", "git+", "http")):
                continue
            match = re.match(r"\s*([A-Za-z0-9_.-]+)\s*(.*)", line)
            if not match:
                continue
            package_name = match.group(1).lower().replace("_", "-")
            if package_name in CORE_PYTHON_PACKAGES and package_name not in versions:
                versions[package_name] = (match.group(2) or "installed").strip() or "installed"

    return versions


@dataclass(frozen=True)
class ProjectEnvironment:
    root: str
    framework: str
    tailwind_version: str | None
    app_root: str | None
    uses_src: bool
    package_manager: str | None
    style_path: str | None
    unlayered_reset: bool
    core_versions: dict[str, str] = field(default_factory=dict)

    @property
    def is_next(self) -> bool:
        return self.framework.startswith("Next.js")

    @property
    def tailwind_major(self) -> int | None:
        if not self.tailwind_version:
            return None
        try:
            return int(self.tailwind_version.lstrip("v").split(".", 1)[0])
        except (TypeError, ValueError):
            return None


def _read_text(path: Path, limit: int = 200_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def _read_package_json(root: Path) -> dict:
    raw = _read_text(root / "package.json")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _detect_framework(package: dict, root: Path) -> str:
    deps: dict[str, str] = {}
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        value = package.get(key)
        if isinstance(value, dict):
            deps.update({str(k): str(v) for k, v in value.items()})

    def has(*names: str) -> bool:
        return any(name in deps for name in names)

    if has("next"):
        router = "app router" if (root / "app").is_dir() or (root / "src" / "app").is_dir() else "pages router"
        return f"Next.js ({router})"
    if has("astro"):
        return "Astro"
    if has("@angular/core"):
        return "Angular"
    if has("nuxt"):
        return "Nuxt"
    if has("svelte", "@sveltejs/kit"):
        return "Svelte"
    if has("vue"):
        return "Vue"
    if has("react"):
        return "React + Vite" if has("vite") else "React"
    if has("vite"):
        return "Vite"
    if has("electron"):
        return "Electron"
    if (root / "index.html").is_file():
        return "Static HTML"
    return "unknown"


def _detect_package_manager(package: dict, root: Path) -> str | None:
    declared = package.get("packageManager")
    if isinstance(declared, str) and declared.strip():
        return declared.split("@", 1)[0]
    for name, manager in (
        ("pnpm-lock.yaml", "pnpm"),
        ("yarn.lock", "yarn"),
        ("bun.lockb", "bun"),
        ("bun.lock", "bun"),
        ("package-lock.json", "npm"),
    ):
        if (root / name).is_file():
            return manager
    return None


def _detect_tailwind(package: dict, root: Path) -> tuple[str | None, str | None, bool]:
    """Return (version, style_path, unlayered_reset)."""
    for relative in _STYLE_CANDIDATES:
        candidate = root / relative
        if not candidate.is_file():
            continue
        content = _read_text(candidate, limit=20_000)
        if _TAILWIND_V4_IMPORT.search(content):
            version = "v4"
        elif _TAILWIND_V3_DIRECTIVE.search(content):
            version = "v3"
        else:
            version = None
        reset = bool(_UNLAYERED_RESET.search(content))
        if version:
            return version, relative, reset

    deps: dict[str, str] = {}
    for key in ("dependencies", "devDependencies"):
        value = package.get(key)
        if isinstance(value, dict):
            deps.update({str(k): str(v) for k, v in value.items()})
    declared = deps.get("tailwindcss")
    if declared:
        match = re.search(r"(\d+)\.", str(declared))
        if match:
            major = int(match.group(1))
            return (f"v{major}" if major in {3, 4} else None), None, False
    return None, None, False


def detect_project_environment(cwd: Path | str) -> ProjectEnvironment:
    root = Path(cwd)
    package = _read_package_json(root)
    framework = _detect_framework(package, root)
    tailwind_version, style_path, unlayered_reset = _detect_tailwind(package, root)

    if (root / "src" / "app").is_dir():
        app_root = "src/app"
    elif (root / "app").is_dir():
        app_root = "app"
    elif (root / "src" / "pages").is_dir():
        app_root = "src/pages"
    elif (root / "pages").is_dir():
        app_root = "pages"
    else:
        app_root = None

    uses_src = app_root.startswith("src/") if app_root else (root / "src").is_dir()

    return ProjectEnvironment(
        root=str(root),
        framework=framework,
        tailwind_version=tailwind_version,
        app_root=app_root,
        uses_src=uses_src,
        package_manager=_detect_package_manager(package, root),
        style_path=style_path,
        unlayered_reset=unlayered_reset,
        core_versions=_declared_versions(package, root),
    )


def render_project_environment_block(env: ProjectEnvironment) -> str:
    lines = [
        "<project_environment>",
        f"framework: {env.framework}",
        f"source_layout: {'src/' if env.uses_src else 'root'}",
        f"app_root: {env.app_root or 'n/a'}",
        f"tailwind: {env.tailwind_version or 'not detected'}",
    ]
    if env.style_path:
        lines.append(f"globals_css: {env.style_path}")
    if env.package_manager:
        lines.append(f"package_manager: {env.package_manager}")
    if env.core_versions:
        rendered = "; ".join(
            f"{name} {version}" for name, version in sorted(env.core_versions.items())[:12]
        )
        lines.append(f"installed_versions: {rendered}")
        lines.append(
            "Use these versions only. Import a package only if it is listed here "
            "or already present in package.json / pyproject.toml."
        )

    if env.tailwind_major == 4:
        lines.append(
            "WARNING: Tailwind v4 is installed. Keep the existing "
            '`@import "tailwindcss";` line. Do NOT add a v3 `@tailwind base;` '
            "preflight, and do NOT add an unlayered reset such as "
            "`* { margin: 0; padding: 0; }`. Put any reset inside "
            "`@layer base {  }`. Edit this file with read_file then edit_file."
        )
    elif env.tailwind_major == 3:
        lines.append(
            "Tailwind v3 is installed. Keep the existing `@tailwind base;`, "
            "`@tailwind components;`, `@tailwind utilities;` directives."
        )
    if env.unlayered_reset:
        lines.append(
            "WARNING: the current globals.css has an unlayered `* { margin: 0; "
            "padding: 0; }` reset. Remove it or move it inside `@layer base`."
        )

    lines.append("</project_environment>")
    return "\n".join(lines)


def ensure_project_environment(
    cwd: Path | str,
    *,
    force: bool = False,
) -> str:
    """Detect the environment once per session and cache the prompt block."""
    state = get_session_state(cwd)
    if state.project_environment and not force:
        return state.project_environment
    block = render_project_environment_block(detect_project_environment(cwd))
    state.project_environment = block
    return block


__all__ = [
    "ProjectEnvironment",
    "detect_project_environment",
    "ensure_project_environment",
    "is_protected_file",
    "protected_file_kind",
    "render_project_environment_block",
]
