"""Open Agent Skills (`SKILL.md`) parser, discovery index, and lazy resource loader."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from pathlib import Path
import re
from typing import Literal

from config.config import Config
from config.loader import get_config_dir

logger = logging.getLogger(__name__)

_SKILL_FILENAME = "SKILL.md"
_MAX_FRONTMATTER_BYTES = 16 * 1024
_NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_BUILTIN_SKILLS_DIR = Path(__file__).resolve().parent / "builtin"

SkillScope = Literal["workspace", "user", "builtin"]


def get_builtin_skills_dir() -> Path:
    """Return the package-bundled built-in skills directory."""
    return _BUILTIN_SKILLS_DIR


@dataclass
class SkillMetadata:
    """Lightweight skill index entry loaded at startup without reading full bodies."""

    name: str
    description: str
    path: Path
    base_dir: Path
    scope: SkillScope
    source_root: Path
    license: str | None = None
    compatibility: str | None = None
    allowed_tools: list[str] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)
    enabled: bool = True
    disable_model_invocation: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "description": self.description,
            "path": str(self.path),
            "base_dir": str(self.base_dir),
            "scope": self.scope,
            "license": self.license,
            "compatibility": self.compatibility,
            "allowed_tools": list(self.allowed_tools),
            "metadata": dict(self.metadata),
            # Surfaced separately for the Skills Hub; still sourced from the same
            # frontmatter `metadata:` map (no second index).
            "author": self.metadata.get("author"),
            "version": self.metadata.get("version"),
            "source": self.metadata.get("source"),
            "enabled": self.enabled,
            "disable_model_invocation": self.disable_model_invocation,
        }


@dataclass
class SkillConflict:
    """A skill name defined in more than one scope root.

    Precedence already decides which copy runs. This record exists so the Skills
    Hub can *show* the shadowed copies instead of silently hiding them.
    """

    name: str
    kept_scope: SkillScope
    kept_path: Path
    shadowed: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kept_scope": self.kept_scope,
            "kept_path": str(self.kept_path),
            "shadowed": list(self.shadowed),
        }


@dataclass
class SkillDocument:
    """Lazily loaded skill body + bundled resource listing."""

    meta: SkillMetadata
    body: str
    resources: list[str] = field(default_factory=list)
    resource_content: str | None = None
    resource_path: str | None = None
    truncated: bool = False


_ESCAPED_YAML_CHAR_RE = re.compile(r"""\\([\\"'nrt])""")
_YAML_ESCAPE_MAP = {
    "\\": "\\",
    '"': '"',
    "'": "'",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}


def _unescape_quotes(text: str) -> str:
    """Clean literal escaped quote sequences (`\\\"`, `\\'`) often left in YAML descriptions."""
    return text.replace('\\"', '"').replace("\\'", "'")


def _strip_quotes(raw: str) -> str:
    val = raw.strip()
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        inner = val[1:-1]
        return _ESCAPED_YAML_CHAR_RE.sub(lambda m: _YAML_ESCAPE_MAP[m.group(1)], inner)
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return _unescape_quotes(val[1:-1].replace("''", "'"))
    return _unescape_quotes(val)


def parse_skill_frontmatter(text: str) -> tuple[dict[str, object], str]:
    """Parse Open Agent Skills YAML frontmatter (`--- ... ---`) and return (fields, body)."""
    normalized = text.lstrip("\ufeff")
    if not normalized.startswith("---"):
        return {}, normalized.strip()

    lines = normalized.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, normalized.strip()

    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, normalized.strip()

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :]).strip()

    fields: dict[str, object] = {}
    i = 0
    while i < len(fm_lines):
        line = fm_lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if ":" not in line or line.startswith((" ", "\t", "-")):
            i += 1
            continue

        key, rest = line.split(":", 1)
        key = key.strip().lower()
        val_raw = rest.strip()

        # Folded/literal scalar block (`>` or `|`)
        if val_raw in {">", "|", ">-", "|-"}:
            block: list[str] = []
            i += 1
            while i < len(fm_lines):
                nxt = fm_lines[i]
                if nxt and not nxt.startswith((" ", "\t")):
                    break
                block.append(nxt.strip())
                i += 1
            joiner = "\n" if val_raw.startswith("|") else " "
            fields[key] = _unescape_quotes(joiner.join(part for part in block if part).strip())
            continue

        # Nested map or YAML list
        if not val_raw:
            items_list: list[str] = []
            nested_map: dict[str, str] = {}
            i += 1
            while i < len(fm_lines):
                nxt = fm_lines[i]
                nxt_strip = nxt.strip()
                if not nxt_strip:
                    i += 1
                    continue
                if not nxt.startswith((" ", "\t")):
                    break
                if nxt_strip.startswith("- "):
                    items_list.append(_strip_quotes(nxt_strip[2:]))
                elif ":" in nxt_strip:
                    sub_k, sub_v = nxt_strip.split(":", 1)
                    nested_map[sub_k.strip()] = _strip_quotes(sub_v)
                i += 1
            fields[key] = items_list if items_list else nested_map
            continue

        # Inline JSON/YAML array: [a, b]
        if val_raw.startswith("[") and val_raw.endswith("]"):
            inner = val_raw[1:-1].strip()
            fields[key] = [_strip_quotes(x) for x in inner.split(",") if x.strip()] if inner else []
        else:
            fields[key] = _strip_quotes(val_raw)
        i += 1

    return fields, body


def _parse_allowed_tools(raw: object) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str):
        return [tok for tok in raw.replace(",", " ").split() if tok]
    return []


class SkillLoader:
    """Discovers Open Agent Skills lazily and enforces workspace/skill path safety."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._index: dict[str, SkillMetadata] = {}
        self._conflicts: list[SkillConflict] = []
        self._discovered = False

    def search_roots(self) -> list[tuple[Path, SkillScope]]:
        """Return candidate skill directories ordered from highest to lowest precedence."""
        cwd = Path(self.config.cwd).resolve()
        home = Path.home()
        cfg_dir = get_config_dir()

        roots: list[tuple[Path, SkillScope]] = [
            (cwd / ".agents" / "skills", "workspace"),
            (cwd / ".kryth" / "skills", "workspace"),
        ]
        for extra in getattr(self.config.skills, "search_paths", []):
            p = Path(extra)
            if not p.is_absolute():
                p = cwd / p
            roots.append((p, "workspace"))
        roots.extend([
            (home / ".agents" / "skills", "user"),
            (cfg_dir / "skills", "user"),
            (get_builtin_skills_dir(), "builtin"),
        ])

        deduped: list[tuple[Path, SkillScope]] = []
        seen: set[Path] = set()
        for root, scope in roots:
            try:
                resolved = root.resolve()
            except OSError:
                resolved = root
            if resolved not in seen:
                seen.add(resolved)
                deduped.append((root, scope))
        return deduped

    def discover(self, *, force: bool = False) -> dict[str, SkillMetadata]:
        """Scan skill directories for lightweight `SKILL.md` frontmatter metadata."""
        if self._discovered and not force:
            return dict(self._index)

        skills_cfg = getattr(self.config, "skills", None)
        if skills_cfg is not None and not skills_cfg.enabled:
            self._index = {}
            self._conflicts = []
            self._discovered = True
            return {}

        disabled = {s.strip().lower() for s in (skills_cfg.disabled if skills_cfg else [])}
        discovered: dict[str, SkillMetadata] = {}
        conflicts: dict[str, SkillConflict] = {}

        for root, scope in self.search_roots():
            if not root.is_dir():
                continue
            # Walk each root recursively so skills can live in a category folder
            # (e.g. builtin/design/<name>/) while flat skills (<root>/<name>/)
            # keep working exactly as before. A directory that contains SKILL.md
            # is registered as a skill and not descended into further.
            self._scan_root(root, scope, disabled, discovered, conflicts)

        self._index = discovered
        self._conflicts = list(conflicts.values())
        self._discovered = True
        return dict(self._index)

    def conflicts(self) -> list[dict[str, object]]:
        """Skill names shadowed by a higher-precedence root."""
        self.discover()
        return [conflict.to_dict() for conflict in self._conflicts]

    def _scan_root(
        self,
        root: Path,
        scope: SkillScope,
        disabled: set[str],
        discovered: dict[str, SkillMetadata],
        conflicts: dict[str, SkillConflict],
    ) -> None:
        """Recursively register `SKILL.md` skills under *root*."""
        try:
            entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return

        for entry in entries:
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            skill_md = entry / _SKILL_FILENAME
            if skill_md.is_file():
                meta = self._read_frontmatter_only(skill_md, entry, root, scope, disabled)
                if meta is None:
                    continue
                # Higher-precedence root wins on name collision; within a root the
                # first sorted match wins. The shadowed copy is recorded so the
                # Skills Hub can report the conflict instead of hiding it.
                existing = discovered.get(meta.name)
                if existing is None:
                    discovered[meta.name] = meta
                else:
                    record = conflicts.setdefault(
                        meta.name,
                        SkillConflict(
                            name=meta.name,
                            kept_scope=existing.scope,
                            kept_path=existing.path,
                        ),
                    )
                    record.shadowed.append(
                        {
                            "scope": meta.scope,
                            "path": str(meta.path),
                            "enabled": "true" if meta.enabled else "false",
                        }
                    )
                # Do not descend into a skill directory: scripts/, references/ and
                # assets/ are resources, not skills.
                continue
            # Not a skill directory: keep walking to find nested skills.
            self._scan_root(entry, scope, disabled, discovered, conflicts)

    def _read_frontmatter_only(
        self,
        skill_md: Path,
        base_dir: Path,
        source_root: Path,
        scope: SkillScope,
        disabled: set[str],
    ) -> SkillMetadata | None:
        try:
            with open(skill_md, "r", encoding="utf-8", errors="replace") as f:
                snippet = f.read(_MAX_FRONTMATTER_BYTES)
        except OSError:
            return None

        fields, body = parse_skill_frontmatter(snippet)
        raw_name = str(fields.get("name") or base_dir.name).strip().lower()
        if not raw_name or len(raw_name) > 64:
            return None
        if not _NAME_RE.match(raw_name):
            raw_name = re.sub(r"[^a-z0-9-]+", "-", raw_name).strip("-")[:64]
        if not raw_name:
            return None

        desc = str(fields.get("description") or "").strip()
        if not desc:
            first_line = next(
                (ln.strip().lstrip("# ") for ln in body.splitlines() if ln.strip()),
                f"Agent skill at {base_dir.name}",
            )
            desc = first_line[:240]

        meta_map = fields.get("metadata")
        metadata = (
            {str(k): str(v) for k, v in meta_map.items()}
            if isinstance(meta_map, dict)
            else {}
        )

        raw_dmi = str(
            fields.get("disable-model-invocation")
            or fields.get("disable_model_invocation")
            or ""
        ).strip().lower()
        disable_model_invocation = raw_dmi in {"1", "true", "yes"}

        return SkillMetadata(
            name=raw_name,
            description=desc,
            path=skill_md,
            base_dir=base_dir,
            scope=scope,
            source_root=source_root,
            license=str(fields["license"]).strip() if fields.get("license") else None,
            compatibility=str(fields["compatibility"]).strip() if fields.get("compatibility") else None,
            allowed_tools=_parse_allowed_tools(fields.get("allowed-tools") or fields.get("allowed_tools")),
            metadata=metadata,
            enabled=raw_name not in disabled,
            disable_model_invocation=disable_model_invocation,
        )

    def list_skills(self, *, include_disabled: bool = False) -> list[SkillMetadata]:
        index = self.discover()
        items = list(index.values())
        if not include_disabled:
            items = [s for s in items if s.enabled]
        return items

    def prompt_index_lines(self, *, max_items: int = 40) -> list[str]:
        """Compact index for system prompt (~40-80 bytes per skill)."""
        lines: list[str] = []
        for meta in self.list_skills(include_disabled=False):
            if meta.disable_model_invocation:
                continue
            desc = " ".join(meta.description.split())
            # Keep the index dense: names + a short trigger phrase only. The full
            # description is available from `skill_search`, and the body from
            # `skill_load`.
            if len(desc) > 110:
                desc = desc[:107] + "..."
            lines.append(f"- `{meta.name}` ({meta.scope}): {desc}")
            if len(lines) >= max_items:
                break
        return lines

    def _list_bundled_resources(self, base_dir: Path, *, limit: int = 60) -> list[str]:
        resources: list[str] = []
        resolved_base = base_dir.resolve()
        for folder_name in ("scripts", "references", "assets"):
            sub = resolved_base / folder_name
            if not sub.is_dir():
                continue
            for item in sorted(sub.rglob("*")):
                if item.is_file():
                    try:
                        rel = item.resolve().relative_to(resolved_base).as_posix()
                    except ValueError:
                        continue
                    resources.append(rel)
                    if len(resources) >= limit:
                        return resources
        return resources

    def load_skill(
        self,
        name: str,
        *,
        resource: str | None = None,
        max_chars: int | None = None,
    ) -> SkillDocument:
        """Lazily load full `SKILL.md` instructions or a bundled resource file."""
        index = self.discover()
        key = name.strip().lower()
        meta = index.get(key)
        if meta is None:
            raise KeyError(f"Unknown skill '{name}'. Use `skill_search` to list installed skills.")
        if not meta.enabled:
            raise PermissionError(f"Skill '{name}' is disabled in configuration.")

        limit = max_chars or int(getattr(self.config.skills, "max_loaded_chars", 24_000))
        resources = self._list_bundled_resources(meta.base_dir)

        if resource:
            resolved_base = meta.base_dir.resolve()
            target = (resolved_base / resource).resolve()
            if not target.is_relative_to(resolved_base):
                raise PermissionError(f"Access denied: resource '{resource}' escapes skill directory.")
            if not target.is_file():
                raise FileNotFoundError(f"Resource '{resource}' not found in skill '{meta.name}'.")
            content = target.read_text(encoding="utf-8", errors="replace")
            truncated = len(content) > limit
            if truncated:
                content = content[:limit] + "\n...[truncated]"
            return SkillDocument(
                meta=meta,
                body="",
                resources=resources,
                resource_content=content,
                resource_path=resource,
                truncated=truncated,
            )

        raw = meta.path.read_text(encoding="utf-8", errors="replace")
        _, body = parse_skill_frontmatter(raw)
        truncated = len(body) > limit
        if truncated:
            body = body[:limit] + "\n...[truncated]"
        return SkillDocument(
            meta=meta,
            body=body,
            resources=resources,
            truncated=truncated,
        )
