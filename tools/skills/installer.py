"""Vercel Skills CLI (`npx skills`) adapter + safe HTTPS fallback for Agent Skills."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
from typing import Literal
import urllib.parse
import urllib.request
import zipfile

from config.config import Config
from tools.skills.loader import SkillLoader, _parse_allowed_tools, parse_skill_frontmatter

logger = logging.getLogger(__name__)

_SAFE_SOURCE_RE = re.compile(r"^[A-Za-z0-9._/@:-]+$")
_SAFE_SKILL_NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_LOCKFILE_NAME = ".skill-lock.json"
_DEFAULT_MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
_MAX_ARCHIVE_BYTES = _DEFAULT_MAX_ARCHIVE_BYTES
_MAX_DIRECT_SKILL_BYTES = 512 * 1024
_MAX_ARCHIVE_ENTRY_BYTES = 2 * 1024 * 1024
_MAX_SKILL_TOTAL_BYTES = 15 * 1024 * 1024
_MAX_ARCHIVE_FILES = 200
_MAX_GITHUB_API_REQUESTS = 35
_SKILL_RESOURCE_SUBDIRS = frozenset({"scripts", "references", "assets"})
_IGNORED_SKILL_SUBDIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv"})
_PRIORITY_SKILL_COLLECTION_DIRS = (".agents", ".claude", "skills")
_DISALLOWED_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]"}


def _get_max_archive_bytes() -> int:
    """Return configurable max GitHub archive download size (env override or default 100 MB)."""
    raw = os.environ.get("KRYTH_SKILL_MAX_ARCHIVE_BYTES", "").strip()
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return max(1, int(_MAX_ARCHIVE_BYTES))


class SkillInstallError(RuntimeError):
    """Raised when skill search, installation, or removal fails safely."""


@dataclass
class SkillSearchHit:
    name: str
    source: str
    description: str = ""
    url: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "source": self.source,
            "description": self.description,
            "url": self.url,
        }


@dataclass
class ParsedSkillSource:
    raw: str
    kind: Literal["github_repo", "github_subdir", "direct_skill_md", "local_path"]
    normalized_source: str
    owner: str | None = None
    repo: str | None = None
    branch: str | None = None
    subpath: str | None = None
    skill_hint: str | None = None
    direct_url: str | None = None
    local_path: Path | None = None
    npx_source: str | None = None
    global_hint: bool | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "raw": self.raw,
            "kind": self.kind,
            "normalized_source": self.normalized_source,
            "owner": self.owner,
            "repo": self.repo,
            "branch": self.branch,
            "subpath": self.subpath,
            "skill_hint": self.skill_hint,
            "direct_url": self.direct_url,
            "local_path": str(self.local_path) if self.local_path is not None else None,
            "npx_source": self.npx_source,
        }


@dataclass
class InspectedSkillCandidate:
    name: str
    description: str
    allowed_tools: list[str] = field(default_factory=list)
    rel_path: str = "SKILL.md"

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "description": self.description,
            "allowed_tools": list(self.allowed_tools),
            "rel_path": self.rel_path,
        }


@dataclass
class SkillInspectResult:
    parsed: ParsedSkillSource
    skills: list[InspectedSkillCandidate]

    def to_dict(self) -> dict[str, object]:
        return {
            "parsed": self.parsed.to_dict(),
            "skills": [s.to_dict() for s in self.skills],
            "count": len(self.skills),
        }


@dataclass
class SkillInstallResult:
    name: str
    install_dir: Path
    source: str
    method: str  # "vercel_cli" | "github_contents" | "github_archive" | "direct_url" | "local_import"
    sha256: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "install_dir": str(self.install_dir),
            "source": self.source,
            "method": self.method,
            "sha256": self.sha256,
            "warnings": list(self.warnings),
        }


def _find_npx() -> str | None:
    if os.name == "nt":
        return shutil.which("npx.cmd") or shutil.which("npx")
    return shutil.which("npx")


def _strip_cli_prefix(raw: str) -> tuple[str, str | None, bool | None]:
    """Strip pasted CLI prefixes (`npx skills add ...`, `pnpm dlx skills add ...`, etc.)."""
    cleaned = raw.strip()
    if any(ch in cleaned for ch in ("\n", "\r", "\0", ";", "&", "|", "`", "$", "(", ")", "<", ">")):
        raise SkillInstallError(f"Unsafe characters in skill source: {cleaned!r}")

    lowered = cleaned.lower()
    if not re.match(r"^(?:npx(?:\.cmd)?|pnpm(?:\.cmd)?|bunx|skills)(?:\s+|$)", lowered):
        return cleaned, None, None

    try:
        tokens = shlex.split(cleaned, posix=(os.name != "nt"))
    except ValueError as exc:
        raise SkillInstallError(f"Malformed pasted command: {exc}") from exc

    if not tokens:
        return cleaned, None, None

    idx = 0
    head = Path(tokens[0]).name.lower()
    if head in {"npx", "npx.cmd", "bunx"}:
        idx = 1
    elif head in {"pnpm", "pnpm.cmd"} and len(tokens) > 1 and tokens[1].lower() == "dlx":
        idx = 2

    # Consume package runner flags like `--yes`, `-y`
    while idx < len(tokens) and tokens[idx].lower() in {"-y", "--yes"}:
        idx += 1

    skill_hint: str | None = None
    global_hint: bool | None = None
    if idx < len(tokens) and Path(tokens[idx]).name.lower() == "skills":
        idx += 1
        while idx < len(tokens) and tokens[idx].startswith("-"):
            flag_tok = tokens[idx].lower()
            if flag_tok in {"-g", "--global"}:
                global_hint = True
            idx += 1
        if idx < len(tokens) and tokens[idx].lower() in {"add", "i", "install"}:
            idx += 1
    elif idx == 0:
        return cleaned, None, None

    positional: list[str] = []
    while idx < len(tokens):
        tok = tokens[idx]
        tok_lower = tok.lower()
        if tok_lower in {"-g", "--global"}:
            global_hint = True
            idx += 1
            continue
        if tok_lower in {"-y", "--yes", "--copy", "-a", "--all"}:
            idx += 1
            continue
        if tok_lower in {"-s", "--skill"} and idx + 1 < len(tokens):
            skill_hint = tokens[idx + 1].strip().strip("\"'")
            idx += 2
            continue
        if tok_lower.startswith("--skill="):
            skill_hint = tok.split("=", 1)[1].strip().strip("\"'")
            idx += 1
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        positional.append(tok.strip().strip("\"'"))
        idx += 1

    if not positional:
        raise SkillInstallError("Pasted CLI command did not specify a skill repository or URL.")
    return positional[0], skill_hint, global_hint


def _sanitize_skill_name(raw_name: str, *, fallback: str = "") -> str:
    candidate = raw_name.strip().lower()
    if ".." in candidate or "/" in candidate or "\\" in candidate:
        raise SkillInstallError(f"Unsafe skill name: {raw_name!r}")
    normalized = re.sub(r"[^a-z0-9-]+", "-", candidate).strip("-")[:64]
    if normalized and _SAFE_SKILL_NAME_RE.match(normalized):
        return normalized
    if fallback:
        fb = re.sub(r"[^a-z0-9-]+", "-", fallback.strip().lower()).strip("-")[:64]
        if fb and _SAFE_SKILL_NAME_RE.match(fb):
            return fb
    raise SkillInstallError(f"Invalid skill name: {raw_name!r}")


def _validate_https_url(url: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise SkillInstallError("Only valid https:// URLs are permitted.")
    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise SkillInstallError("HTTPS URL must not embed credentials.")
    host = (parsed.hostname or "").lower()
    if not host or host in _DISALLOWED_HOSTS:
        raise SkillInstallError(f"Unsafe host in skill URL: {host!r}")
    segments = [seg for seg in parsed.path.split("/") if seg]
    if any(seg in {".", ".."} for seg in segments):
        raise SkillInstallError("Skill URL must not contain relative traversal segments.")
    return parsed


def _is_local_path_source(raw: str) -> bool:
    cleaned = raw.strip()
    if not cleaned:
        return False
    if cleaned.startswith(("https://", "http://")):
        return False
    if re.match(r"^[A-Za-z]:[\\/]", cleaned):
        return True
    if cleaned.startswith(("./", "../", ".\\", "..\\", "/", "\\", "~", "file://")):
        return True
    candidate = Path(cleaned).expanduser()
    return candidate.exists()


def parse_skill_source(raw: str) -> ParsedSkillSource:
    """Normalize any GitHub/skills.sh/direct SKILL.md URL, CLI command, or local path."""
    if not raw or not raw.strip():
        raise SkillInstallError(
            "Skill source cannot be empty (paste a GitHub URL, owner/repo, SKILL.md URL, npx command, or local path)."
        )

    core, cli_skill_hint, global_hint = _strip_cli_prefix(raw)
    if cli_skill_hint:
        cli_skill_hint = _sanitize_skill_name(cli_skill_hint)

    if core.startswith("http://"):
        raise SkillInstallError("Only https:// URLs, owner/repo shorthands, or local paths are permitted.")

    if _is_local_path_source(core):
        if core.startswith("file://"):
            local_p = Path(urllib.request.url2pathname(urllib.parse.urlparse(core).path)).expanduser()
        else:
            local_p = Path(core).expanduser()
        return ParsedSkillSource(
            raw=raw,
            kind="local_path",
            normalized_source=str(local_p),
            skill_hint=cli_skill_hint,
            local_path=local_p,
            global_hint=global_hint,
        )

    if ".." in core:
        raise SkillInstallError(f"Unsafe traversal sequence in skill source: {core!r}")

    if core.startswith("https://"):
        parsed_url = _validate_https_url(core)
        host = (parsed_url.hostname or "").lower()
        parts = [urllib.parse.unquote(p) for p in parsed_url.path.split("/") if p]

        # Convert GitHub blob SKILL.md link into direct raw URL transparently.
        if host == "github.com" and len(parts) >= 5 and parts[2] == "blob" and parts[-1].lower() == "skill.md":
            owner, repo = parts[0], parts[1].removesuffix(".git")
            branch = parts[3]
            file_tail = "/".join(parts[4:])
            raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{file_tail}"
            hint = parts[-2].lower() if len(parts) >= 6 else repo.lower()
            return ParsedSkillSource(
                raw=raw,
                kind="direct_skill_md",
                normalized_source=raw_url,
                owner=owner,
                repo=repo,
                branch=branch,
                skill_hint=cli_skill_hint or hint,
                direct_url=raw_url,
                global_hint=global_hint,
            )

        if parsed_url.path.lower().endswith("/skill.md"):
            parent_seg = parts[-2].lower() if len(parts) >= 2 else ""
            return ParsedSkillSource(
                raw=raw,
                kind="direct_skill_md",
                normalized_source=core,
                branch=parts[2] if host == "raw.githubusercontent.com" and len(parts) >= 4 else None,
                skill_hint=cli_skill_hint or (parent_seg if parent_seg and "." not in parent_seg else None),
                direct_url=core,
                global_hint=global_hint,
            )

        if host == "skills.sh":
            if len(parts) < 2:
                raise SkillInstallError(f"Invalid skills.sh URL: {core}")
            owner, repo = parts[0], parts[1]
            hint = cli_skill_hint or (parts[2].lower() if len(parts) >= 3 else None)
            if hint:
                hint = _sanitize_skill_name(hint)
            norm = f"{owner}/{repo}@{hint}" if hint else f"{owner}/{repo}"
            return ParsedSkillSource(
                raw=raw,
                kind="github_repo",
                normalized_source=norm,
                owner=owner,
                repo=repo,
                skill_hint=hint,
                npx_source=norm,
                global_hint=global_hint,
            )

        if host == "github.com":
            if len(parts) < 2:
                raise SkillInstallError(f"Invalid GitHub URL: {core}")
            owner, repo = parts[0], parts[1].removesuffix(".git")
            if len(parts) >= 5 and parts[2] == "tree":
                branch = parts[3]
                subpath = "/".join(parts[4:]).strip("/")
                if not subpath:
                    return ParsedSkillSource(
                        raw=raw,
                        kind="github_repo",
                        normalized_source=f"{owner}/{repo}",
                        owner=owner,
                        repo=repo,
                        branch=branch,
                        skill_hint=cli_skill_hint,
                        npx_source=f"https://github.com/{owner}/{repo}",
                        global_hint=global_hint,
                    )
                tree_url = f"https://github.com/{owner}/{repo}/tree/{branch}/{subpath}"
                return ParsedSkillSource(
                    raw=raw,
                    kind="github_subdir",
                    normalized_source=tree_url,
                    owner=owner,
                    repo=repo,
                    branch=branch,
                    subpath=subpath,
                    skill_hint=cli_skill_hint,
                    npx_source=tree_url,
                    global_hint=global_hint,
                )

            repo_norm = f"{owner}/{repo}"
            return ParsedSkillSource(
                raw=raw,
                kind="github_repo",
                normalized_source=f"{repo_norm}@{cli_skill_hint}" if cli_skill_hint else repo_norm,
                owner=owner,
                repo=repo,
                skill_hint=cli_skill_hint,
                npx_source=f"https://github.com/{owner}/{repo}",
                global_hint=global_hint,
            )

        raise SkillInstallError(
            f"Unsupported URL '{core}'. Expected GitHub repo/tree URL, skills.sh URL, or https://.../SKILL.md."
        )

    if not _SAFE_SOURCE_RE.match(core):
        raise SkillInstallError(f"Invalid skill source format: {core!r}")

    repo_part = core
    at_hint: str | None = None
    if "@" in repo_part:
        repo_part, at_hint = repo_part.split("@", 1)
        at_hint = _sanitize_skill_name(at_hint)
    hint = cli_skill_hint or at_hint

    segments = [seg for seg in repo_part.split("/") if seg]
    if len(segments) < 2:
        raise SkillInstallError(
            f"Invalid skill source '{core}'. Expected 'owner/repo', URL, or existing local folder."
        )
    owner, repo = segments[0], segments[1].removesuffix(".git")
    if len(segments) > 2:
        subpath = "/".join(segments[2:])
        tree_url = f"https://github.com/{owner}/{repo}/tree/main/{subpath}"
        return ParsedSkillSource(
            raw=raw,
            kind="github_subdir",
            normalized_source=tree_url,
            owner=owner,
            repo=repo,
            branch="main",
            subpath=subpath,
            skill_hint=hint,
            npx_source=tree_url,
            global_hint=global_hint,
        )

    norm = f"{owner}/{repo}@{hint}" if hint else f"{owner}/{repo}"
    return ParsedSkillSource(
        raw=raw,
        kind="github_repo",
        normalized_source=norm,
        owner=owner,
        repo=repo,
        skill_hint=hint,
        npx_source=norm,
        global_hint=global_hint,
    )


def _validate_source(source: str) -> str:
    return parse_skill_source(source).normalized_source


def _run_npx_sync(args: list[str], cwd: Path, timeout: float = 60.0) -> tuple[int, str, str]:
    npx_bin = _find_npx()
    if not npx_bin:
        return 127, "", "npx not found on PATH"
    cmd = [npx_bin, "--yes", "skills", *args]
    env = os.environ.copy()
    env.setdefault("CI", "1")
    env.setdefault("NO_COLOR", "1")
    env.setdefault("npm_config_loglevel", "silent")
    env.setdefault("npm_config_update_notifier", "false")
    env.setdefault("npm_config_fund", "false")
    env.setdefault("npm_config_yes", "true")
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", f"npx skills timed out after {timeout:.0f}s"
    except OSError as exc:
        return 1, "", str(exc)


def _strip_ansi(text: str) -> str:
    return re.sub(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])", "", text)


async def find_skills(query: str, cwd: Path | None = None) -> list[SkillSearchHit]:
    """Search for Open Agent Skills via Vercel `npx skills find` with GitHub API fallback."""
    work_dir = cwd or Path.cwd()
    clean_query = query.strip()
    if any(ch in clean_query for ch in (";", "&", "|", "`", "$", "(", ")", "<", ">")):
        raise SkillInstallError("Invalid search query characters.")

    if _find_npx() and clean_query:
        rc, out, _ = await asyncio.to_thread(_run_npx_sync, ["find", clean_query], work_dir, 25.0)
        if rc == 0 and out.strip():
            hits = _parse_skills_find_output(_strip_ansi(out))
            if hits:
                return hits

    # Fallback: query GitHub for repositories containing SKILL.md / agent-skills
    return await asyncio.to_thread(_search_github_skills, clean_query)


def _parse_skills_find_output(output: str) -> list[SkillSearchHit]:
    hits: list[SkillSearchHit] = []
    seen: set[str] = set()
    # Matches patterns like `owner/repo@skill-name` or `https://skills.sh/owner/repo/skill-name`
    for line in _strip_ansi(output).splitlines():
        clean = line.strip()
        if not clean:
            continue
        m = re.search(r"([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)@([A-Za-z0-9._-]+)", clean)
        if m:
            source, name = m.group(1), m.group(2)
            key = f"{source}@{name}"
            if key not in seen:
                seen.add(key)
                hits.append(
                    SkillSearchHit(
                        name=name,
                        source=source,
                        description=f"Vercel Skills CLI package ({key})",
                        url=f"https://skills.sh/{source}/{name}",
                    )
                )
    return hits


def _search_github_skills(query: str) -> list[SkillSearchHit]:
    q = f"{query} agent-skills SKILL.md".strip() if query else "agent-skills SKILL.md"
    encoded = urllib.parse.quote(q)
    url = f"https://api.github.com/search/repositories?q={encoded}&per_page=15"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "KRYTH-Skills/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        logger.debug("GitHub skill search failed: %s", exc)
        return []

    hits: list[SkillSearchHit] = []
    for item in data.get("items") or []:
        full_name = str(item.get("full_name") or "").strip()
        name = str(item.get("name") or "").strip()
        if not full_name or not name:
            continue
        hits.append(
            SkillSearchHit(
                name=name,
                source=full_name,
                description=str(item.get("description") or "").strip(),
                url=str(item.get("html_url") or "") or None,
            )
        )
    return hits


def _target_skills_root(config: Config, *, global_install: bool) -> Path:
    if global_install:
        return Path.home() / ".agents" / "skills"
    return Path(config.cwd).resolve() / ".agents" / "skills"


def _update_lockfile(
    skills_root: Path,
    skill_name: str,
    source: str,
    sha256: str,
    method: str,
) -> None:
    lock_path = skills_root.parent / _LOCKFILE_NAME
    try:
        data: dict[str, object] = {}
        if lock_path.is_file():
            loaded = json.loads(lock_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        skills_map = data.get("skills")
        if not isinstance(skills_map, dict):
            skills_map = {}
        skills_map[skill_name] = {
            "source": source,
            "method": method,
            "sha256": sha256,
        }
        data["version"] = 1
        data["skills"] = skills_map
        tmp = lock_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(lock_path)
    except OSError as exc:
        logger.debug("Failed to update %s: %s", lock_path, exc)


def _hash_skill_md(skill_dir: Path) -> str:
    md = skill_dir / "SKILL.md"
    if not md.is_file():
        return ""
    return hashlib.sha256(md.read_bytes()).hexdigest()


def _fetch_direct_skill_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "KRYTH-Skills/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_bytes = resp.read(_MAX_DIRECT_SKILL_BYTES + 1)
    except Exception as exc:
        raise SkillInstallError(f"Failed to download SKILL.md from '{url}': {exc}") from exc

    if len(raw_bytes) > _MAX_DIRECT_SKILL_BYTES:
        raise SkillInstallError("Downloaded SKILL.md exceeds maximum allowed size (512 KB).")
    if not raw_bytes.strip():
        raise SkillInstallError(f"Downloaded SKILL.md from '{url}' was empty.")
    return raw_bytes.decode("utf-8", errors="replace")


def _parse_and_validate_skill_md(
    text: str,
    *,
    fallback_name: str | None = None,
    require_frontmatter: bool = True,
) -> tuple[str, str, list[str]]:
    fields, _ = parse_skill_frontmatter(text)
    raw_name = str(fields.get("name") or "").strip().lower()
    raw_desc = str(fields.get("description") or "").strip()
    if require_frontmatter and (not raw_name or not raw_desc):
        raise SkillInstallError(
            "SKILL.md must define valid YAML frontmatter with both 'name' and 'description'."
        )
    safe_name = _sanitize_skill_name(raw_name or (fallback_name or ""), fallback=fallback_name or "")
    allowed = _parse_allowed_tools(fields.get("allowed-tools") or fields.get("allowed_tools"))
    return safe_name, raw_desc or f"Agent skill '{safe_name}'", allowed


class _GitHubContentsUnavailable(Exception):
    """Raised when GitHub Contents API is unavailable or incomplete, allowing zip fallback."""


class _RawFileTooLarge(Exception):
    """Raised when a single raw file exceeds its per-file byte limit."""


@dataclass
class _DiscoveredGitHubSkill:
    cand: InspectedSkillCandidate
    skill_dir_posix: str
    skill_md_bytes: bytes
    branch: str
    dir_entries: list[dict[str, object]]


def _prepare_skill_dest_dir(dest_root: Path, folder_name: str) -> tuple[Path, Path]:
    resolved_root = dest_root.resolve()
    resolved_root.mkdir(parents=True, exist_ok=True)
    dest_dir = (resolved_root / folder_name).resolve()
    if dest_dir == resolved_root or not dest_dir.is_relative_to(resolved_root):
        raise SkillInstallError("Resolved destination escapes skills directory.")
    dest_dir.mkdir(parents=True, exist_ok=True)
    return resolved_root, dest_dir


def _safe_skill_target_file(dest_dir: Path, rel_path_str: str) -> Path:
    normalized = rel_path_str.replace("\\", "/").strip("/")
    rel_path = Path(normalized)
    if not normalized or rel_path.is_absolute() or ".." in rel_path.parts or "." in rel_path.parts:
        raise SkillInstallError(f"Unsafe relative path in skill package: {rel_path_str!r}")
    target = (dest_dir / rel_path).resolve()
    if target == dest_dir or not target.is_relative_to(dest_dir):
        raise SkillInstallError(f"Skill file path escapes destination directory: {rel_path_str!r}")
    return target


def _encode_github_rel_path(rel_posix: str) -> str:
    parts = [seg for seg in rel_posix.strip("/").split("/") if seg]
    for seg in parts:
        if seg in {".", ".."} or "\\" in seg:
            raise SkillInstallError(f"Unsafe repository path segment: {rel_posix!r}")
    return "/".join(urllib.parse.quote(seg, safe="") for seg in parts)


def _github_api_json(url: str) -> object:
    parsed_url = _validate_https_url(url)
    if (parsed_url.hostname or "").lower() != "api.github.com":
        raise SkillInstallError(f"Unexpected GitHub API host: {parsed_url.hostname!r}")
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "KRYTH-Skills/1.0",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read(4 * 1024 * 1024 + 1)
    except Exception as exc:
        raise _GitHubContentsUnavailable(f"GitHub API request failed for '{url}': {exc}") from exc

    if len(raw) > 4 * 1024 * 1024:
        raise _GitHubContentsUnavailable(f"GitHub API payload exceeded 4 MB for '{url}'.")
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise _GitHubContentsUnavailable(f"Invalid JSON returned from GitHub API '{url}': {exc}") from exc


def _github_contents_entries(
    owner: str,
    repo: str,
    branch: str,
    subpath: str = "",
) -> list[dict[str, object]]:
    encoded_path = _encode_github_rel_path(subpath)
    path_suffix = f"/{encoded_path}" if encoded_path else ""
    api_url = (
        f"https://api.github.com/repos/{urllib.parse.quote(owner, safe='')}/"
        f"{urllib.parse.quote(repo, safe='')}/contents{path_suffix}"
        f"?ref={urllib.parse.quote(branch, safe='')}"
    )
    payload = _github_api_json(api_url)
    if isinstance(payload, dict):
        if payload.get("type") == "file":
            return [payload]
        raise _GitHubContentsUnavailable(f"Unexpected object from GitHub contents API at '{subpath}'.")
    if not isinstance(payload, list):
        raise _GitHubContentsUnavailable(f"Unexpected GitHub contents payload for '{owner}/{repo}'.")
    return [item for item in payload if isinstance(item, dict)]


def _raw_github_url(
    owner: str,
    repo: str,
    branch: str,
    rel_repo_path: str,
    entry: dict[str, object] | None = None,
) -> str:
    candidate = entry.get("download_url") if isinstance(entry, dict) else None
    if isinstance(candidate, str) and candidate.startswith("https://"):
        parsed_cand = _validate_https_url(candidate)
        if (parsed_cand.hostname or "").lower() in {"raw.githubusercontent.com", "github.com"}:
            return candidate
    encoded_path = _encode_github_rel_path(rel_repo_path)
    encoded_branch = urllib.parse.quote(branch, safe="/")
    raw_url = (
        f"https://raw.githubusercontent.com/{urllib.parse.quote(owner, safe='')}/"
        f"{urllib.parse.quote(repo, safe='')}/{encoded_branch}/{encoded_path}"
    )
    _validate_https_url(raw_url)
    return raw_url


def _fetch_raw_github_bytes(
    owner: str,
    repo: str,
    branch: str,
    rel_repo_path: str,
    *,
    entry: dict[str, object] | None = None,
    max_bytes: int,
) -> bytes:
    raw_url = _raw_github_url(owner, repo, branch, rel_repo_path, entry=entry)
    req = urllib.request.Request(raw_url, headers={"User-Agent": "KRYTH-Skills/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read(max_bytes + 1)
    except Exception as exc:
        raise _GitHubContentsUnavailable(f"Failed to download raw file '{raw_url}': {exc}") from exc
    if len(data) > max_bytes:
        raise _RawFileTooLarge(f"Raw file '{rel_repo_path}' exceeds {max_bytes} bytes.")
    return data


def _build_discovered_skill_from_bytes(
    *,
    repo: str,
    branch: str,
    skill_dir_posix: str,
    md_bytes: bytes,
    dir_entries: list[dict[str, object]],
) -> _DiscoveredGitHubSkill | None:
    text = md_bytes.decode("utf-8", errors="replace")
    folder_fallback = skill_dir_posix.rsplit("/", 1)[-1] if skill_dir_posix else repo
    try:
        clean_name, desc, allowed = _parse_and_validate_skill_md(
            text,
            fallback_name=folder_fallback,
            require_frontmatter=False,
        )
    except SkillInstallError:
        return None
    cand = InspectedSkillCandidate(
        name=clean_name,
        description=desc,
        allowed_tools=allowed,
        rel_path=skill_dir_posix or ".",
    )
    return _DiscoveredGitHubSkill(
        cand=cand,
        skill_dir_posix=skill_dir_posix,
        skill_md_bytes=md_bytes,
        branch=branch,
        dir_entries=dir_entries,
    )


def _filter_discovered_skills(
    discovered: list[_DiscoveredGitHubSkill],
    parsed: ParsedSkillSource,
    *,
    requested_skill: str | None = None,
) -> list[_DiscoveredGitHubSkill]:
    filter_name = (requested_skill or parsed.skill_hint or "").strip().lower()
    if not filter_name:
        return discovered
    matched = [
        item
        for item in discovered
        if item.cand.name == filter_name
        or (item.skill_dir_posix.rsplit("/", 1)[-1].lower() if item.skill_dir_posix else "") == filter_name
    ]
    return matched


def _discover_github_via_contents(
    parsed: ParsedSkillSource,
    *,
    requested_skill: str | None = None,
) -> tuple[str, list[_DiscoveredGitHubSkill]]:
    if not parsed.owner or not parsed.repo:
        raise SkillInstallError(f"Cannot resolve GitHub owner/repo from '{parsed.raw}'.")

    branches: list[str] = []
    for b in (parsed.branch, "main", "master"):
        if b and b not in branches:
            branches.append(b)

    start_path = (parsed.subpath or "").strip("/")
    resolved_branch = ""
    root_entries: list[dict[str, object]] | None = None
    last_exc: Exception | None = None
    for branch in branches:
        try:
            root_entries = _github_contents_entries(parsed.owner, parsed.repo, branch, start_path)
            resolved_branch = branch
            break
        except _GitHubContentsUnavailable as exc:
            last_exc = exc
            continue

    if root_entries is None or not resolved_branch:
        raise _GitHubContentsUnavailable(f"GitHub Contents API unavailable for '{parsed.owner}/{parsed.repo}'.") from last_exc

    filter_name = (requested_skill or parsed.skill_hint or "").strip().lower()
    dir_cache: dict[str, list[dict[str, object]]] = {start_path: root_entries}
    discovered: list[_DiscoveredGitHubSkill] = []
    seen_skill_dirs: set[str] = set()
    api_calls = 0

    def _entry_priority(entry: dict[str, object]) -> tuple[int, str]:
        name_lower = str(entry.get("name") or "").lower()
        if filter_name and name_lower == filter_name:
            return (0, name_lower)
        if name_lower in _PRIORITY_SKILL_COLLECTION_DIRS:
            return (1, name_lower)
        return (2, name_lower)

    queue: list[tuple[str, int]] = [(start_path, 0)]
    visited_dirs: set[str] = set()
    search_complete = True

    while queue:
        cur_dir, depth = queue.pop(0)
        if cur_dir in visited_dirs:
            continue
        visited_dirs.add(cur_dir)

        if cur_dir in dir_cache:
            entries = dir_cache[cur_dir]
        else:
            if api_calls >= _MAX_GITHUB_API_REQUESTS:
                search_complete = False
                break
            api_calls += 1
            entries = _github_contents_entries(parsed.owner, parsed.repo, resolved_branch, cur_dir)
            dir_cache[cur_dir] = entries

        skill_entry = next(
            (e for e in entries if e.get("type") == "file" and e.get("name") == "SKILL.md"),
            None,
        )
        if skill_entry is not None and cur_dir not in seen_skill_dirs:
            rel_md_path = f"{cur_dir}/SKILL.md" if cur_dir else "SKILL.md"
            size_hint = skill_entry.get("size")
            if isinstance(size_hint, int) and size_hint > _MAX_DIRECT_SKILL_BYTES:
                raise SkillInstallError(
                    f"Remote SKILL.md '{rel_md_path}' exceeds maximum allowed size (512 KB)."
                )
            try:
                md_bytes = _fetch_raw_github_bytes(
                    parsed.owner,
                    parsed.repo,
                    resolved_branch,
                    rel_md_path,
                    entry=skill_entry,
                    max_bytes=_MAX_DIRECT_SKILL_BYTES,
                )
            except _RawFileTooLarge as exc:
                raise SkillInstallError(str(exc)) from exc
            item = _build_discovered_skill_from_bytes(
                repo=parsed.repo,
                branch=resolved_branch,
                skill_dir_posix=cur_dir,
                md_bytes=md_bytes,
                dir_entries=entries,
            )
            if item is not None:
                seen_skill_dirs.add(cur_dir)
                discovered.append(item)
                # Once a subdirectory skill (or matching requested root skill) is located, stop walking into unrelated branches.
                if cur_dir != "" or (filter_name and _filter_discovered_skills([item], parsed, requested_skill=filter_name)):
                    if parsed.kind == "github_subdir":
                        continue

        if depth >= 3:
            if any(
                e.get("type") == "dir"
                and str(e.get("name") or "").lower() not in _IGNORED_SKILL_SUBDIRS | _SKILL_RESOURCE_SUBDIRS
                for e in entries
            ):
                search_complete = False
            continue

        # Inside a skill directory at repo root, skip resource subdirs during skill discovery,
        # but check collection folders if present.
        child_dirs = []
        for entry in entries:
            if entry.get("type") != "dir":
                continue
            dname = str(entry.get("name") or "")
            dlower = dname.lower()
            if not dname or dlower in _IGNORED_SKILL_SUBDIRS:
                continue
            if skill_entry is not None and dlower in _SKILL_RESOURCE_SUBDIRS:
                continue
            if dname.startswith(".") and dlower not in {".agents", ".claude"}:
                continue
            child_path = f"{cur_dir}/{dname}" if cur_dir else dname
            child_dirs.append((entry, child_path))

        child_dirs.sort(key=lambda pair: _entry_priority(pair[0]))
        for _, child_path in child_dirs:
            queue.append((child_path, depth + 1))

        if skill_entry is not None and cur_dir == "" and not any(
            str(e.get("name") or "").lower() in _PRIORITY_SKILL_COLLECTION_DIRS for e, _ in child_dirs
        ):
            break

    # If recursive BFS exhausted API budget without locating matching skill, try single-call Git Trees lookup.
    filtered = _filter_discovered_skills(discovered, parsed, requested_skill=requested_skill)
    if (not filtered and not search_complete) or (not discovered and not search_complete):
        tree_url = (
            f"https://api.github.com/repos/{urllib.parse.quote(parsed.owner, safe='')}/"
            f"{urllib.parse.quote(parsed.repo, safe='')}/git/trees/{urllib.parse.quote(resolved_branch, safe='')}"
            "?recursive=1"
        )
        try:
            tree_payload = _github_api_json(tree_url)
            if isinstance(tree_payload, dict) and not tree_payload.get("truncated") and isinstance(tree_payload.get("tree"), list):
                prefix = f"{start_path.lower()}/" if start_path else ""
                md_paths: list[str] = []
                for node in tree_payload["tree"]:
                    if not isinstance(node, dict) or node.get("type") != "blob":
                        continue
                    p = str(node.get("path") or "").strip("/")
                    if p != "SKILL.md" and not p.endswith("/SKILL.md"):
                        continue
                    if prefix and p.lower() != f"{start_path.lower()}/skill.md" and not p.lower().startswith(prefix):
                        continue
                    md_paths.append(p)
                if filter_name:
                    md_paths.sort(key=lambda p: (0 if Path(p).parent.name.lower() == filter_name else 1, p))
                for md_path in md_paths[:25]:
                    sdir = md_path[:-len("/SKILL.md")] if md_path.endswith("/SKILL.md") else ""
                    if sdir in seen_skill_dirs:
                        continue
                    md_bytes = _fetch_raw_github_bytes(
                        parsed.owner,
                        parsed.repo,
                        resolved_branch,
                        md_path,
                        max_bytes=_MAX_DIRECT_SKILL_BYTES,
                    )
                    item = _build_discovered_skill_from_bytes(
                        repo=parsed.repo,
                        branch=resolved_branch,
                        skill_dir_posix=sdir,
                        md_bytes=md_bytes,
                        dir_entries=dir_cache.get(sdir, []),
                    )
                    if item is not None:
                        seen_skill_dirs.add(sdir)
                        discovered.append(item)
                search_complete = True
                filtered = _filter_discovered_skills(discovered, parsed, requested_skill=requested_skill)
        except (_GitHubContentsUnavailable, _RawFileTooLarge, SkillInstallError):
            pass

    if not discovered:
        if search_complete:
            target_label = f"{parsed.owner}/{parsed.repo}"
            raise SkillInstallError(f"No SKILL.md found in repository '{target_label}'.")
        raise _GitHubContentsUnavailable(f"Incomplete Contents API scan for '{parsed.owner}/{parsed.repo}'.")

    if filter_name and not filtered:
        if search_complete:
            available = ", ".join(item.cand.name for item in discovered[:10])
            raise SkillInstallError(
                f"Skill '{filter_name}' not found in '{parsed.normalized_source}'. Available: {available}"
            )
        raise _GitHubContentsUnavailable(f"Skill '{filter_name}' not found before Contents API limit.")

    return resolved_branch, (filtered if filter_name else discovered)


def _install_from_github_contents(
    parsed: ParsedSkillSource,
    skill_name: str | None,
    dest_root: Path,
) -> SkillInstallResult:
    """Install a GitHub skill by downloading only its skill directory via Contents + raw.githubusercontent.com."""
    assert parsed.owner and parsed.repo
    requested_skill = _sanitize_skill_name(skill_name) if skill_name else parsed.skill_hint
    resolved_branch, matches = _discover_github_via_contents(parsed, requested_skill=requested_skill)
    chosen = matches[0]
    folder_name = _sanitize_skill_name(chosen.cand.name, fallback=parsed.repo)

    entries = chosen.dir_entries
    if not entries:
        entries = _github_contents_entries(parsed.owner, parsed.repo, resolved_branch, chosen.skill_dir_posix)

    staged_files: list[tuple[str, bytes]] = [("SKILL.md", chosen.skill_md_bytes)]
    total_bytes = len(chosen.skill_md_bytes)
    prefix_dir = chosen.skill_dir_posix
    is_root_skill = prefix_dir == ""

    aux_queue: list[tuple[str, list[dict[str, object]]]] = [(prefix_dir, entries)]
    visited_aux_dirs: set[str] = set()
    api_calls = 0

    while aux_queue and len(staged_files) < _MAX_ARCHIVE_FILES and total_bytes < _MAX_SKILL_TOTAL_BYTES:
        cur_dir, cur_entries = aux_queue.pop(0)
        if cur_dir in visited_aux_dirs:
            continue
        visited_aux_dirs.add(cur_dir)

        for entry in cur_entries:
            if len(staged_files) >= _MAX_ARCHIVE_FILES or total_bytes >= _MAX_SKILL_TOTAL_BYTES:
                break
            etype = str(entry.get("type") or "")
            ename = str(entry.get("name") or "")
            if not ename or ename in {".", ".."} or "\\" in ename or "/" in ename:
                continue
            if etype == "symlink":
                continue

            entry_repo_path = str(entry.get("path") or "").strip("/") or (f"{cur_dir}/{ename}" if cur_dir else ename)
            if prefix_dir:
                if not entry_repo_path.startswith(f"{prefix_dir}/"):
                    continue
                rel_to_skill = entry_repo_path[len(prefix_dir) + 1 :]
            else:
                rel_to_skill = entry_repo_path

            if not rel_to_skill or ".." in Path(rel_to_skill).parts:
                continue

            if etype == "dir":
                dlower = ename.lower()
                if dlower in _IGNORED_SKILL_SUBDIRS:
                    continue
                # At repo root, only download canonical resource folders (scripts/, references/, assets/).
                if is_root_skill and cur_dir == "" and dlower not in _SKILL_RESOURCE_SUBDIRS:
                    continue
                if ename.startswith("."):
                    continue
                if api_calls >= _MAX_GITHUB_API_REQUESTS:
                    continue
                api_calls += 1
                try:
                    sub_entries = _github_contents_entries(parsed.owner, parsed.repo, resolved_branch, entry_repo_path)
                    aux_queue.append((entry_repo_path, sub_entries))
                except _GitHubContentsUnavailable:
                    continue
            elif etype == "file":
                if rel_to_skill == "SKILL.md":
                    continue
                # At repo root, only fetch SKILL.md and canonical resource subdirs (skip large unrelated root files).
                if is_root_skill and cur_dir == "":
                    continue
                size_hint = entry.get("size")
                remaining = _MAX_SKILL_TOTAL_BYTES - total_bytes
                per_file_cap = min(_MAX_ARCHIVE_ENTRY_BYTES, remaining)
                if per_file_cap <= 0:
                    break
                if isinstance(size_hint, int) and size_hint > per_file_cap:
                    continue
                try:
                    content = _fetch_raw_github_bytes(
                        parsed.owner,
                        parsed.repo,
                        resolved_branch,
                        entry_repo_path,
                        entry=entry,
                        max_bytes=per_file_cap,
                    )
                except (_RawFileTooLarge, _GitHubContentsUnavailable):
                    continue
                staged_files.append((rel_to_skill, content))
                total_bytes += len(content)

    resolved_root, dest_dir = _prepare_skill_dest_dir(dest_root, folder_name)
    for rel_path_str, content in staged_files:
        target_file = _safe_skill_target_file(dest_dir, rel_path_str)
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_bytes(content)

    sha = _hash_skill_md(dest_dir)
    _update_lockfile(resolved_root, folder_name, parsed.normalized_source, sha, "github_contents")
    return SkillInstallResult(
        name=folder_name,
        install_dir=dest_dir,
        source=parsed.normalized_source,
        method="github_contents",
        sha256=sha,
    )


def _fetch_github_archive_bytes(owner: str, repo: str, preferred_branch: str | None = None) -> bytes:
    max_bytes = _get_max_archive_bytes()
    max_mb = max(1, round(max_bytes / (1024 * 1024)))
    candidates: list[str] = []
    for b in (preferred_branch, "main", "master"):
        if b and b not in candidates:
            candidates.append(b)
    for branch in candidates:
        archive_url = f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/{branch}"
        req = urllib.request.Request(archive_url, headers={"User-Agent": "KRYTH-Skills/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                archive_bytes = resp.read(max_bytes + 1)
            if len(archive_bytes) > max_bytes:
                raise SkillInstallError(
                    f"GitHub archive for '{owner}/{repo}' exceeds maximum allowed size ({max_mb} MB). "
                    f"Try pasting a direct SKILL.md URL or a /tree/<branch>/<subpath> skill URL instead."
                )
            if archive_bytes:
                return archive_bytes
        except SkillInstallError:
            raise
        except Exception:
            continue
    raise SkillInstallError(f"Unable to download GitHub archive for '{owner}/{repo}'.")


def _assert_safe_zip_archive(zf: zipfile.ZipFile) -> None:
    for info in zf.infolist():
        if Path(info.filename).is_absolute() or ".." in Path(info.filename).parts:
            raise SkillInstallError(f"Unsafe path traversal entry in archive: {info.filename!r}")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == stat.S_IFLNK:
            raise SkillInstallError(f"Refusing symlink entry in skill archive: {info.filename!r}")


def _strip_zip_root(filename: str) -> str:
    parts = [p for p in Path(filename).parts if p not in ("", ".")]
    if len(parts) <= 1:
        return "/".join(parts)
    return "/".join(parts[1:])


def _discover_zip_skills(
    zf: zipfile.ZipFile,
    parsed: ParsedSkillSource,
    *,
    requested_skill: str | None = None,
) -> list[tuple[str, InspectedSkillCandidate]]:
    _assert_safe_zip_archive(zf)

    skill_entries = [
        info
        for info in zf.infolist()
        if not info.is_dir() and Path(info.filename).name == "SKILL.md"
    ]
    if not skill_entries:
        target_label = f"{parsed.owner}/{parsed.repo}" if parsed.owner and parsed.repo else parsed.normalized_source
        raise SkillInstallError(f"No SKILL.md found in repository '{target_label}'.")

    subpath_clean = (parsed.subpath or "").strip("/").lower()
    results: list[tuple[str, InspectedSkillCandidate]] = []
    for info in skill_entries:
        rel_md = _strip_zip_root(info.filename)
        rel_dir = Path(rel_md).parent.as_posix().strip(".")
        rel_dir_lower = rel_dir.lower()

        if parsed.kind == "github_subdir" and subpath_clean:
            if rel_dir_lower != subpath_clean and not rel_dir_lower.startswith(f"{subpath_clean}/"):
                continue

        if info.file_size > _MAX_DIRECT_SKILL_BYTES:
            continue
        raw_text = zf.read(info.filename).decode("utf-8", errors="replace")
        folder_fallback = Path(info.filename).parent.name
        if folder_fallback in {"", "."} or folder_fallback.startswith(f"{parsed.repo}-"):
            folder_fallback = parsed.repo or "skill"
        try:
            clean_name, desc, allowed = _parse_and_validate_skill_md(
                raw_text,
                fallback_name=folder_fallback,
                require_frontmatter=False,
            )
        except SkillInstallError:
            continue

        cand = InspectedSkillCandidate(
            name=clean_name,
            description=desc,
            allowed_tools=allowed,
            rel_path=rel_dir or ".",
        )
        results.append((info.filename, cand))

    if not results:
        raise SkillInstallError(
            f"No matching SKILL.md found under '{parsed.subpath or parsed.normalized_source}'."
        )

    filter_name = (requested_skill or parsed.skill_hint or "").strip().lower()
    if filter_name:
        matched = [
            pair
            for pair in results
            if pair[1].name == filter_name or Path(pair[0]).parent.name.lower() == filter_name
        ]
        if not matched:
            available = ", ".join(pair[1].name for pair in results[:10])
            raise SkillInstallError(
                f"Skill '{filter_name}' not found in '{parsed.normalized_source}'. Available: {available}"
            )
        return matched

    return results


def _install_from_direct_skill_md(
    parsed: ParsedSkillSource,
    dest_root: Path,
    *,
    skill_name: str | None = None,
) -> SkillInstallResult:
    assert parsed.direct_url
    text = _fetch_direct_skill_text(parsed.direct_url)
    clean_name, _, _ = _parse_and_validate_skill_md(
        text,
        fallback_name=skill_name or parsed.skill_hint,
        require_frontmatter=True,
    )
    if skill_name:
        clean_name = _sanitize_skill_name(skill_name)

    resolved_root = dest_root.resolve()
    resolved_root.mkdir(parents=True, exist_ok=True)
    dest_dir = (resolved_root / clean_name).resolve()
    if dest_dir == resolved_root or not dest_dir.is_relative_to(resolved_root):
        raise SkillInstallError("Resolved destination escapes skills directory.")
    dest_dir.mkdir(parents=True, exist_ok=True)

    target_md = (dest_dir / "SKILL.md").resolve()
    if not target_md.is_relative_to(dest_dir):
        raise SkillInstallError("Target SKILL.md escapes skill directory.")
    target_md.write_text(text, encoding="utf-8")

    sha = _hash_skill_md(dest_dir)
    _update_lockfile(resolved_root, clean_name, parsed.direct_url, sha, "direct_url")
    return SkillInstallResult(
        name=clean_name,
        install_dir=dest_dir,
        source=parsed.direct_url,
        method="direct_url",
        sha256=sha,
    )


def _install_from_github_archive(
    source_or_parsed: str | ParsedSkillSource,
    skill_name: str | None,
    dest_root: Path,
) -> SkillInstallResult:
    """Safely download and extract a SKILL.md directory from GitHub archive HTTPS."""
    parsed = (
        source_or_parsed
        if isinstance(source_or_parsed, ParsedSkillSource)
        else parse_skill_source(source_or_parsed)
    )
    if not parsed.owner or not parsed.repo:
        raise SkillInstallError(f"Cannot resolve GitHub owner/repo from '{parsed.raw}'.")

    requested_skill = _sanitize_skill_name(skill_name) if skill_name else parsed.skill_hint
    archive_bytes = _fetch_github_archive_bytes(parsed.owner, parsed.repo, preferred_branch=parsed.branch)

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
        matches = _discover_zip_skills(zf, parsed, requested_skill=requested_skill)
        chosen_md, chosen_cand = matches[0]

        parent_posix = Path(chosen_md).parent.as_posix().strip(".")
        skill_prefix = f"{parent_posix}/" if parent_posix else ""
        folder_name = _sanitize_skill_name(chosen_cand.name, fallback=parsed.repo)

        resolved_root = dest_root.resolve()
        resolved_root.mkdir(parents=True, exist_ok=True)
        dest_dir = (resolved_root / folder_name).resolve()
        if dest_dir == resolved_root or not dest_dir.is_relative_to(resolved_root):
            raise SkillInstallError("Resolved destination escapes skills directory.")
        dest_dir.mkdir(parents=True, exist_ok=True)

        extracted_count = 0
        for info in zf.infolist():
            if info.is_dir():
                continue
            if skill_prefix and not info.filename.startswith(skill_prefix):
                continue
            rel = info.filename[len(skill_prefix) :]
            if not rel:
                continue
            rel_path = Path(rel)
            if ".." in rel_path.parts or rel_path.is_absolute():
                raise SkillInstallError(f"Unsafe zip-slip entry in archive: {info.filename!r}")
            if info.file_size > _MAX_ARCHIVE_ENTRY_BYTES:
                continue
            target_file = (dest_dir / rel).resolve()
            if not target_file.is_relative_to(dest_dir):
                raise SkillInstallError(f"Archive member escapes skill directory: {info.filename!r}")
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_bytes(zf.read(info.filename))
            extracted_count += 1
            if extracted_count >= _MAX_ARCHIVE_FILES:
                break

    sha = _hash_skill_md(dest_dir)
    _update_lockfile(resolved_root, folder_name, parsed.normalized_source, sha, "github_archive")
    return SkillInstallResult(
        name=folder_name,
        install_dir=dest_dir,
        source=parsed.normalized_source,
        method="github_archive",
        sha256=sha,
    )


def _inspect_local_sync(parsed: ParsedSkillSource) -> SkillInspectResult:
    assert parsed.local_path is not None
    src = parsed.local_path.expanduser().resolve()
    if not src.exists():
        raise SkillInstallError(f"Local skill path does not exist: {src}")

    if src.is_file():
        if src.name != "SKILL.md":
            raise SkillInstallError(
                f"Expected a directory containing SKILL.md or a SKILL.md file (got '{src.name}')."
            )
        text = src.read_text(encoding="utf-8", errors="replace")
        name, desc, allowed = _parse_and_validate_skill_md(
            text, fallback_name=src.parent.name, require_frontmatter=False
        )
        return SkillInspectResult(
            parsed=parsed,
            skills=[InspectedSkillCandidate(name=name, description=desc, allowed_tools=allowed, rel_path="SKILL.md")],
        )

    if src.is_dir():
        direct_md = src / "SKILL.md"
        if direct_md.is_file():
            text = direct_md.read_text(encoding="utf-8", errors="replace")
            name, desc, allowed = _parse_and_validate_skill_md(
                text, fallback_name=src.name, require_frontmatter=False
            )
            return SkillInspectResult(
                parsed=parsed,
                skills=[InspectedSkillCandidate(name=name, description=desc, allowed_tools=allowed, rel_path=".")],
            )
        discovered: list[InspectedSkillCandidate] = []
        for child in sorted(src.iterdir(), key=lambda p: p.name.lower()):
            if child.is_symlink() or not child.is_dir() or child.name.startswith("."):
                continue
            md = child / "SKILL.md"
            if md.is_file():
                text = md.read_text(encoding="utf-8", errors="replace")
                try:
                    name, desc, allowed = _parse_and_validate_skill_md(
                        text, fallback_name=child.name, require_frontmatter=False
                    )
                    discovered.append(
                        InspectedSkillCandidate(
                            name=name,
                            description=desc,
                            allowed_tools=allowed,
                            rel_path=child.name,
                        )
                    )
                except SkillInstallError:
                    continue
        if discovered:
            return SkillInspectResult(parsed=parsed, skills=discovered)
        raise SkillInstallError(f"Directory does not contain any SKILL.md files: {src}")

    raise SkillInstallError(f"Unsupported local path type: {src}")


async def inspect_skill_source(config: Config, source: str) -> SkillInspectResult:
    """Inspect a pasted URL, shorthand, CLI command, or local path without installing yet."""
    del config
    parsed = parse_skill_source(source)

    if parsed.kind == "local_path":
        return await asyncio.to_thread(_inspect_local_sync, parsed)

    if parsed.kind == "direct_skill_md":
        assert parsed.direct_url
        text = await asyncio.to_thread(_fetch_direct_skill_text, parsed.direct_url)
        name, desc, allowed = _parse_and_validate_skill_md(
            text, fallback_name=parsed.skill_hint, require_frontmatter=True
        )
        return SkillInspectResult(
            parsed=parsed,
            skills=[InspectedSkillCandidate(name=name, description=desc, allowed_tools=allowed, rel_path="SKILL.md")],
        )

    assert parsed.owner and parsed.repo
    try:
        _, matches_contents = await asyncio.to_thread(
            _discover_github_via_contents,
            parsed,
        )
        return SkillInspectResult(
            parsed=parsed,
            skills=[item.cand for item in matches_contents],
        )
    except _GitHubContentsUnavailable:
        pass

    archive_bytes = await asyncio.to_thread(
        _fetch_github_archive_bytes,
        parsed.owner,
        parsed.repo,
        parsed.branch,
    )

    def _scan_zip() -> SkillInspectResult:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
            matches = _discover_zip_skills(zf, parsed)
            return SkillInspectResult(parsed=parsed, skills=[cand for _, cand in matches])

    return await asyncio.to_thread(_scan_zip)


def import_local_skill(
    config: Config,
    source_path: str,
    *,
    skill_name: str | None = None,
    global_install: bool = False,
) -> SkillInstallResult:
    """Safely import a local skill directory or `SKILL.md` file with path-containment validation."""
    raw = source_path.strip()
    if not raw:
        raise SkillInstallError("Local skill folder or SKILL.md path cannot be empty.")

    src = Path(raw).expanduser().resolve()
    if not src.exists():
        raise SkillInstallError(f"Local skill path does not exist: {src}")

    if src.is_file():
        if src.name != "SKILL.md":
            raise SkillInstallError(
                f"Expected a directory containing SKILL.md or a SKILL.md file (got '{src.name}')."
            )
        src_dir = src.parent
        md_file = src
        copy_single_file = True
    elif src.is_dir():
        direct_md = src / "SKILL.md"
        if direct_md.is_file():
            src_dir = src
            md_file = direct_md
            copy_single_file = False
        elif skill_name:
            # Support importing a specific subfolder when a multi-skill local folder was inspected.
            sub_dir = (src / skill_name).resolve()
            if not sub_dir.is_relative_to(src) or not (sub_dir / "SKILL.md").is_file():
                raise SkillInstallError(f"Skill '{skill_name}' not found under local directory '{src}'.")
            src_dir = sub_dir
            md_file = sub_dir / "SKILL.md"
            copy_single_file = False
        else:
            raise SkillInstallError(f"Directory does not contain a SKILL.md file: {src}")
    else:
        raise SkillInstallError(f"Unsupported skill source type: {src}")

    fm_fields, _ = parse_skill_frontmatter(md_file.read_text(encoding="utf-8", errors="replace"))
    raw_candidate = (
        (skill_name or "").strip().lower()
        or str(fm_fields.get("name") or "").strip().lower()
        or src_dir.name.strip().lower()
    )
    safe_name = _sanitize_skill_name(raw_candidate, fallback=src_dir.name)

    dest_root = _target_skills_root(config, global_install=global_install).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    dest_dir = (dest_root / safe_name).resolve()
    if dest_dir == dest_root or not dest_dir.is_relative_to(dest_root):
        raise SkillInstallError("Resolved destination escapes skills directory.")

    dest_dir.mkdir(parents=True, exist_ok=True)

    if copy_single_file:
        target_md = (dest_dir / "SKILL.md").resolve()
        if not target_md.is_relative_to(dest_dir):
            raise SkillInstallError("Target SKILL.md escapes skill directory.")
        shutil.copy2(md_file, target_md)
    else:
        copied = 0
        ignored_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv"}
        for item in sorted(src_dir.rglob("*")):
            if item.is_symlink():
                continue
            resolved_item = item.resolve()
            if not resolved_item.is_relative_to(src_dir):
                continue
            rel = resolved_item.relative_to(src_dir)
            if any(part in ignored_dirs for part in rel.parts):
                continue
            if ".." in rel.parts or rel.is_absolute():
                continue
            if resolved_item.is_file():
                try:
                    if resolved_item.stat().st_size > _MAX_ARCHIVE_ENTRY_BYTES:
                        continue
                except OSError:
                    continue
                target_file = (dest_dir / rel).resolve()
                if not target_file.is_relative_to(dest_dir):
                    raise SkillInstallError(f"Imported path escapes destination directory: {rel}")
                target_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(resolved_item, target_file)
                copied += 1
                if copied >= _MAX_ARCHIVE_FILES:
                    break

    sha = _hash_skill_md(dest_dir)
    _update_lockfile(dest_root, safe_name, str(src), sha, "local_import")
    return SkillInstallResult(
        name=safe_name,
        install_dir=dest_dir,
        source=str(src),
        method="local_import",
        sha256=sha,
    )


def _install_from_github_source(
    parsed: ParsedSkillSource,
    target_skill: str | None,
    dest_root: Path,
) -> SkillInstallResult:
    """Install from GitHub via targeted Contents/raw download first, falling back to zip archive."""
    try:
        return _install_from_github_contents(parsed, target_skill, dest_root)
    except _GitHubContentsUnavailable as exc:
        logger.debug(
            "GitHub Contents API unavailable for %s (%s); falling back to zip archive.",
            parsed.normalized_source,
            exc,
        )
    return _install_from_github_archive(parsed, target_skill, dest_root)


async def install_skill(
    config: Config,
    source: str,
    *,
    skill_name: str | None = None,
    global_install: bool = False,
) -> SkillInstallResult:
    """Install a skill from any parsed source via Vercel `npx skills` or safe Python download."""
    parsed = parse_skill_source(source)
    if skill_name:
        skill_name = _sanitize_skill_name(skill_name)

    if parsed.kind == "local_path":
        assert parsed.local_path is not None
        return await asyncio.to_thread(
            import_local_skill,
            config,
            str(parsed.local_path),
            skill_name=skill_name,
            global_install=global_install,
        )

    dest_root = _target_skills_root(config, global_install=global_install)
    dest_root.mkdir(parents=True, exist_ok=True)

    if parsed.kind == "direct_skill_md":
        return await asyncio.to_thread(
            _install_from_direct_skill_md,
            parsed,
            dest_root,
            skill_name=skill_name,
        )

    work_dir = Path(config.cwd).resolve()
    before = set(SkillLoader(config).discover(force=True).keys())
    target_skill = skill_name or parsed.skill_hint

    if _find_npx() and parsed.npx_source:
        cli_args = ["add", parsed.npx_source, "-y", "--copy"]
        if target_skill:
            cli_args.extend(["--skill", target_skill])
        if global_install:
            cli_args.append("-g")
        rc, _, _ = await asyncio.to_thread(_run_npx_sync, cli_args, work_dir, 90.0)
        if rc == 0:
            after_map = SkillLoader(config).discover(force=True)
            meta = after_map.get(target_skill) if target_skill else None
            if meta is None:
                added = sorted(set(after_map.keys()) - before)
                if added:
                    meta = after_map[added[0]]
            if meta is not None and (meta.base_dir / "SKILL.md").is_file():
                sha = _hash_skill_md(meta.base_dir)
                _update_lockfile(
                    dest_root.resolve(),
                    meta.name,
                    parsed.normalized_source,
                    sha,
                    "vercel_cli",
                )
                return SkillInstallResult(
                    name=meta.name,
                    install_dir=meta.base_dir,
                    source=parsed.normalized_source,
                    method="vercel_cli",
                    sha256=sha,
                )

    return await asyncio.to_thread(
        _install_from_github_source,
        parsed,
        target_skill,
        dest_root,
    )


async def install_skills(
    config: Config,
    source: str,
    *,
    selected_skills: list[str] | None = None,
    skill_name: str | None = None,
    global_install: bool = False,
) -> list[SkillInstallResult]:
    """Install one or multiple selected skills from any source link or path."""
    names = [s.strip() for s in (selected_skills or []) if str(s).strip()]
    if not names:
        return [
            await install_skill(
                config,
                source,
                skill_name=skill_name,
                global_install=global_install,
            )
        ]

    results: list[SkillInstallResult] = []
    for name in names:
        results.append(
            await install_skill(
                config,
                source,
                skill_name=name,
                global_install=global_install,
            )
        )
    return results


def remove_skill(config: Config, name: str) -> bool:
    """Safely uninstall a skill directory residing within an allowed skills root."""
    loader = SkillLoader(config)
    index = loader.discover(force=True)
    meta = index.get(name.strip().lower())
    if meta is None:
        return False
    if meta.scope == "builtin":
        raise SkillInstallError(
            f"Built-in skill '{meta.name}' cannot be removed; disable it instead."
        )

    resolved_dir = meta.base_dir.resolve()
    resolved_root = meta.source_root.resolve()
    if resolved_dir == resolved_root or not resolved_dir.is_relative_to(resolved_root):
        raise SkillInstallError(f"Refusing to remove unsafe skill directory: {resolved_dir}")

    shutil.rmtree(resolved_dir)
    return True
