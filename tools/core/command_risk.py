"""Centralized command risk classification and shell detection.

This module is the single place that decides how dangerous a shell command is.
It is deliberately shell-aware (POSIX, Windows CMD and PowerShell) and it is
used as an *enforcement input* by :mod:`safety.approval`, not as decorative
metadata.

Design rules
------------
* Normalize before matching: tokenize, strip wrappers (``sudo``, ``cmd /c``,
  ``bash -c``, ``powershell -Command``), expand clustered short flags
  (``-rf`` == ``-r -f``), lowercase programs and flags. Flag order and
  whitespace therefore cannot change the verdict.
* Classify by *program semantics and resolved targets*, not by a list of
  literal strings. ``rm -rf /``, ``rm -r -f /``, ``rm --recursive --force /``
  and ``Remove-Item -Recurse -Force C:\\`` are the same operation.
* Be conservative about ambiguity: an unknown program is MEDIUM (policy
  applies), a destructive operation that we cannot scope is HIGH.

Risk policy (enforced in ``safety/approval.py``):

* CRITICAL — always denied, in every mode including YOLO.
* HIGH     — always requires explicit user approval, even in YOLO.
* MEDIUM   — the configured approval policy decides.
* LOW      — the configured approval policy decides (usually auto-approved).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class RiskLevel(str, Enum):
    """Command risk classification."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return {"low": 0, "medium": 1, "high": 2, "critical": 3}[self.value]


@dataclass(frozen=True)
class CommandAssessment:
    """The result of assessing one command string."""

    risk: RiskLevel
    reasons: tuple[str, ...] = ()
    targets: tuple[Path, ...] = ()
    programs: tuple[str, ...] = ()
    redirections: tuple[Path, ...] = ()
    # Files the command names as operands (read or copied). Reading is not a
    # mutation, so these never change the risk level; they exist so the tool
    # boundary can hand credential-bearing operands to the approval layer.
    # `cat ~/.ssh/id_rsa` is LOW risk and still must never run silently.
    referenced: tuple[Path, ...] = ()
    requires_approval: bool = False
    denied: bool = False

    @property
    def is_destructive(self) -> bool:
        return self.risk in {RiskLevel.HIGH, RiskLevel.CRITICAL}


# ---------------------------------------------------------------------------
# Program tables
# ---------------------------------------------------------------------------

# Destructive deletion programs across all three shells. PowerShell aliases
# (ri) and CMD builtins (del, erase, rd) map onto the same semantics.
DELETE_PROGRAMS = frozenset({
    "rm", "erase", "rmdir", "remove-item", "del", "rd",
})

# Programs that can destroy a disk, a partition or a boot record.
DISK_DESTRUCTIVE_PROGRAMS = frozenset({
    "format", "diskpart", "mkfs", "fdisk", "sfdisk", "parted", "wipefs",
    "diskutil", "shred",
})

# Programs that modify system state and therefore always need approval.
PRIVILEGED_PROGRAMS = frozenset({
    "reg", "regedit", "sc", "net", "bcdedit", "bootrec", "takeown",
    "icacls", "cacls", "attrib", "schtasks", "runas", "sudo", "doas",
    "psexec", "systemctl", "service", "launchctl", "chown", "chmod",
    "shutdown", "reboot", "halt", "poweroff", "init", "killall", "pkill",
})

# Wrappers whose payload must be inspected recursively.
SHELL_WRAPPERS = frozenset({
    "cmd", "powershell", "pwsh", "bash", "sh", "zsh", "dash", "fish",
    "ksh", "wsl",
})

DOWNLOAD_PROGRAMS = frozenset({
    "curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm",
})

CODE_EVAL_PROGRAMS = frozenset({
    "invoke-expression", "iex", "eval", "start-process", "saps", "start",
})

LOW_RISK_PROGRAMS = frozenset({
    "ls", "dir", "cat", "type", "head", "tail", "less", "more", "grep",
    "rg", "ag", "ack", "find", "locate", "where", "which", "whereis",
    "pwd", "whoami", "date", "cal", "uptime", "uname", "hostname", "id",
    "groups", "echo", "printf", "wc", "sort", "uniq", "cut", "tr", "comm",
    "diff", "stat", "file", "du", "df", "ps", "tasklist", "get-process",
    "get-childitem", "gci", "get-content", "gc", "get-location", "gl",
    "select-string", "sls", "test-path", "resolve-path", "get-command",
    "printenv", "env", "set", "ver", "vol", "node", "python", "python3",
    "pip", "npm", "npx", "yarn", "pnpm", "git", "cargo", "go", "dotnet",
    "java", "javac", "mvn", "gradle", "tsc", "bun", "deno", "make",
})

# Programs whose operands are files they read. Their operands are surfaced as
# `referenced` paths so credential protection sees `cat ~/.ssh/id_rsa` even
# though a read is not a mutation.
READ_PROGRAMS = frozenset({
    "cat", "type", "head", "tail", "less", "more", "get-content", "gc",
    "select-string", "sls", "grep", "rg", "findstr", "strings", "xxd",
    "certutil", "base64", "openssl", "get-item", "gi",
})

# Programs whose operands are files they write or copy over. Copying is a
# mutation but not a destructive delete, so it stays MEDIUM and the policy
# decides; the referenced paths let credential protection fire on
# `copy secrets.txt .env`.
FILE_COPY_PROGRAMS = frozenset({
    "copy", "cp", "move", "mv", "robocopy", "xcopy", "tee", "set-content",
    "out-file", "add-content", "scp", "rsync",
})

# Windows system-state tools that were previously unknown (MEDIUM) despite
# being able to disable backups, firewalls, the event log or the audit policy.
SYSTEM_STATE_PROGRAMS = frozenset({
    "vssadmin", "cipher", "netsh", "wmic", "fsutil", "diskperf", "auditpol",
    "wevtutil", "wbadmin",
})

# First arguments that make a system-state program read-only.
_READ_ONLY_VERBS = frozenset({"list", "show", "get", "query", "view", "display", "/?", "help"})

# Interpreters that accept an inline script. When invoked with one of these
# flags the *entire command line is arbitrary code*, so it must never be
# treated as a harmless LOW program merely because the interpreter itself is
# a common development tool.
INTERPRETER_PROGRAMS = frozenset({
    "python", "python3", "node", "perl", "ruby", "php",
})

# Flags that tell an interpreter to execute an inline script supplied on the
# command line. These are the arbitrary-code-entry points.
CODE_EXECUTION_FLAGS = frozenset({
    "-c", "-e", "--eval", "-r", "-command",
})

# Aliases -> canonical semantics.
PROGRAM_ALIASES = {
    "ri": "remove-item",
    "rmdir": "rmdir",
    "rd": "rmdir",
    "del": "erase",
    "erase": "erase",
    "rm": "rm",
    "remove-item": "remove-item",
    "iex": "invoke-expression",
    "iwr": "invoke-webrequest",
    "gci": "get-childitem",
    "gc": "get-content",
    "gl": "get-location",
    "sls": "select-string",
    "saps": "start-process",
}

# Extensions on wrappers that are still the same program.
_EXECUTABLE_SUFFIX = re.compile(r"\.(exe|com|bat|cmd|ps1|sh)$", re.IGNORECASE)

# Single-letter Windows switches we accept as flags rather than POSIX paths.
# Kept deliberately small so "/tmp" and "/etc" stay paths.
_WINDOWS_FLAG_LETTERS = set("sqfdyaricpth")

WINDOWS_PROTECTED_ROOTS = (
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "system32",
    "syswow64",
    "users",
    "recovery",
    "boot",
    "perflogs",
    "$recycle.bin",
    "system volume information",
)

_POSIX_PROTECTED_PREFIXES = (
    "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/proc", "/sbin",
    "/sys", "/usr", "/var", "/opt", "/root",
)

# Redirect target of this form is a device / bit bucket, not a file.
_SAFE_REDIRECT_TARGETS = frozenset({
    "nul", "/dev/null", "$null", "con", "prn", "aux",
})


# ---------------------------------------------------------------------------
# Tokenization
# ---------------------------------------------------------------------------

_SEPARATOR_ORDER = ("&&", "||", "|", ";", "\n")


def split_command_segments(command: str) -> list[str]:
    """Split a compound command on shell operators, leaving quoted text alone."""
    segments: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    index = 0
    length = len(command)

    while index < length:
        char = command[index]

        if quote:
            buffer.append(char)
            if char == "\\" and quote == '"' and index + 1 < length:
                buffer.append(command[index + 1])
                index += 2
                continue
            if char == quote:
                quote = None
            index += 1
            continue

        if char in "\"'":
            quote = char
            buffer.append(char)
            index += 1
            continue

        if char == "\\" and index + 1 < length:
            buffer.append(char)
            buffer.append(command[index + 1])
            index += 2
            continue

        separator = next(
            (sep for sep in _SEPARATOR_ORDER if command.startswith(sep, index)),
            None,
        )
        if separator:
            segments.append("".join(buffer))
            buffer = []
            index += len(separator)
            continue

        if char == "&":
            previous = command[index - 1] if index else ""
            following = command[index + 1] if index + 1 < length else ""
            # Keep redirection syntax (2>&1, >&2) intact; split a bare &.
            if previous in ">" or following.isdigit() or following == "&":
                buffer.append(char)
                index += 1
                continue
            segments.append("".join(buffer))
            buffer = []
            index += 1
            continue

        buffer.append(char)
        index += 1

    segments.append("".join(buffer))
    return [segment.strip() for segment in segments if segment.strip()]


def _tokenize(segment: str) -> list[str]:
    """Tokenize one segment for both POSIX and Windows quoting rules."""
    tokens: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    index = 0
    length = len(segment)
    escapable = set(" \t\n\"'\\;|&<>()$`")

    while index < length:
        char = segment[index]

        if quote:
            if char == quote:
                quote = None
                index += 1
                continue
            if char == "\\" and quote == '"' and index + 1 < length:
                # Inside double quotes a backslash only escapes these in both
                # bash and PowerShell; anywhere else it is a literal path
                # separator (`"C:\Users\me"` must survive intact).
                follower = segment[index + 1]
                if follower in {'"', '\\', '$', '`'}:
                    buffer.append(follower)
                    index += 2
                    continue
                buffer.append(char)
                index += 1
                continue
            if char == "`" and quote == '"' and index + 1 < length:
                buffer.append(segment[index + 1])
                index += 2
                continue
            buffer.append(char)
            index += 1
            continue

        if char in "\"'":
            quote = char
            index += 1
            continue

        if char == "`" and index + 1 < length:
            buffer.append(segment[index + 1])
            index += 2
            continue

        if char == "\\" and index + 1 < length:
            if segment[index + 1] in escapable:
                buffer.append(segment[index + 1])
                index += 2
                continue
            # A literal Windows path separator.
            buffer.append(char)
            index += 1
            continue

        if char.isspace():
            if buffer:
                tokens.append("".join(buffer))
                buffer = []
            index += 1
            continue

        buffer.append(char)
        index += 1

    if buffer:
        tokens.append("".join(buffer))
    return tokens


def _normalize_program(token: str) -> str:
    name = token.strip().strip("\"'").lower()
    name = name.split("\\")[-1].split("/")[-1]
    name = _EXECUTABLE_SUFFIX.sub("", name)
    if name in PROGRAM_ALIASES:
        return PROGRAM_ALIASES[name]
    return name


def _flags(args: list[str]) -> set[str]:
    """Collect normalized flags from `args`.

    `-rf` expands to {r, f}; `--recursive` to {recursive, r}; `/s` to {s}.
    """

    flags: set[str] = set()
    for arg in args:
        low = arg.lower()
        if low.startswith("--") and len(low) > 2:
            name = low[2:]
            flags.add(name)
            if name in {"recursive", "force", "quiet"}:
                flags.add(name[0])
            continue
        if re.fullmatch(r"-[a-z]{1,8}", low):
            flags.update(low[1:])
            continue
        if re.fullmatch(r"/[a-z]{1,2}", low) and set(low[1:]) <= _WINDOWS_FLAG_LETTERS:
            flags.update(low[1:])
            continue
    return flags


def _is_flag(token: str) -> bool:
    low = token.lower()
    if low in {"-", "--"}:
        return True
    if low.startswith("--"):
        return True
    if re.fullmatch(r"-[a-z]{1,8}", low):
        return True
    if re.fullmatch(r"/[a-z]{1,2}", low) and set(low[1:]) <= _WINDOWS_FLAG_LETTERS:
        return True
    return False


def _operands(args: list[str]) -> list[str]:
    return [arg for arg in args if arg and not _is_flag(arg)]


def _referenced_targets(segment: str, cwd: Path | None) -> list[Path]:
    """Files a read/copy segment names as operands, resolved against *cwd*.

    Used only to expose credential-bearing operands to the approval layer; it
    never influences the risk level of a read.
    """

    tokens = _tokenize(segment)
    if not tokens:
        return []
    program = _normalize_program(tokens[0])
    if program not in READ_PROGRAMS and program not in FILE_COPY_PROGRAMS:
        return []

    paths: list[Path] = []
    for operand in _operands(tokens[1:]):
        if "://" in operand or operand.lower().startswith(("http:", "https:")):
            continue
        resolved = _resolve_target(operand, cwd)
        if resolved is not None and resolved not in paths:
            paths.append(resolved)
    return paths


def _collect_referenced(command: str, cwd: Path | None, depth: int = 0) -> list[Path]:
    """Referenced operand paths for every segment, unwrapping shell wrappers."""

    if depth > 4:
        return []
    collected: list[Path] = []
    for segment in split_command_segments(command):
        for path in _referenced_targets(segment, cwd):
            if path not in collected:
                collected.append(path)
        tokens = _tokenize(segment)
        if not tokens:
            continue
        program = _normalize_program(tokens[0])
        if program in SHELL_WRAPPERS:
            inner, _inner_risk, _reason = _extract_wrapper_payload(program, tokens[1:])
            if inner:
                for path in _collect_referenced(inner, cwd, depth + 1):
                    if path not in collected:
                        collected.append(path)
    return collected


# ---------------------------------------------------------------------------
# Target resolution
# ---------------------------------------------------------------------------

def _expand_target(token: str) -> str:
    expanded = token.strip().strip("\"'")
    expanded = re.sub(
        r"%([A-Za-z_][A-Za-z0-9_]*)%",
        lambda match: os.environ.get(match.group(1), match.group(0)),
        expanded,
    )
    expanded = re.sub(
        r"\$env:([A-Za-z_][A-Za-z0-9_]*)",
        lambda match: os.environ.get(match.group(1), match.group(0)),
        expanded,
        flags=re.IGNORECASE,
    )
    expanded = re.sub(
        r"^\$([A-Za-z_][A-Za-z0-9_]*)$",
        lambda match: os.environ.get(match.group(1), match.group(0)),
        expanded,
    )
    if expanded in {"~", "~/"} or expanded.startswith("~/") or expanded.startswith("~\\"):
        expanded = os.path.expanduser(expanded)
    return os.path.expandvars(expanded)


def _resolve_target(token: str, cwd: Path | None) -> Path | None:
    if not token or token in {"*", ".*", "/*"}:
        return None
    expanded = _expand_target(token)
    if not expanded or "$" in expanded or "%" in expanded:
        return None
    try:
        candidate = Path(expanded)
        if not candidate.is_absolute():
            candidate = Path(cwd or Path.cwd()) / candidate
        # normpath collapses `..` without requiring the path to exist.
        return Path(os.path.normpath(str(candidate)))
    except (OSError, ValueError):
        return None


def _is_filesystem_root(path: Path) -> bool:
    drive, tail = os.path.splitdrive(str(path))
    if drive and tail in {"", os.sep, "/"}:
        return True
    parts = path.parts
    return len(parts) <= 1


# How many path components a protected Windows root owns. `C:\Users` and
# `C:\Users\me` are protected; `C:\Users\me\project` is a project, not a root.
_WINDOWS_ROOT_DEPTH = {
    "users": 2,
    "windows": 1,
    "system32": 2,
    "syswow64": 2,
    "program files": 1,
    "program files (x86)": 1,
    "programdata": 1,
    "recovery": 1,
    "boot": 1,
    "perflogs": 1,
    "$recycle.bin": 1,
    "system volume information": 1,
}


def _windows_parts(path: Path) -> tuple[bool, list[str]]:
    text = os.path.normcase(str(path)).replace("/", "\\")
    drive, tail = os.path.splitdrive(text)
    stripped = tail.strip("\\")
    parts = [part for part in stripped.split("\\") if part]
    return bool(drive), parts


def _is_protected_system_path(path: Path) -> bool:
    """True for an OS-owned root itself (or a user profile root)."""

    has_drive, parts = _windows_parts(path)
    if has_drive:
        if not parts:
            return True
        first = parts[0].lower()
        depth = _WINDOWS_ROOT_DEPTH.get(first)
        if depth is not None and len(parts) <= depth:
            return True
    else:
        text = os.path.normcase(str(path)).replace("\\", "/")
        for prefix in _POSIX_PROTECTED_PREFIXES:
            if text == prefix:
                return True
    return False


# OS-owned trees whose *children* are still sensitive. A user profile
# (`C:\Users\me`) is protected at its root, but projects and temp directories
# inside it are ordinary files and must not require approval to delete.
_WINDOWS_SYSTEM_TREES = frozenset({
    "windows", "system32", "syswow64", "program files", "program files (x86)",
    "programdata", "recovery", "boot", "perflogs",
})

# POSIX absolute paths whose first component is an OS-owned root. Deleting
# these is destructive regardless of the host OS, because they denote a
# protected system root rather than a user project.
_POSIX_PROTECTED_ROOTS = frozenset({
    "etc", "usr", "bin", "sbin", "lib", "lib64", "boot", "dev",
    "proc", "sys", "root", "opt", "var",
})


def _is_posix_protected_root(token: str) -> bool:
    """True when *token* is a POSIX absolute path under a protected root.

    e.g. ``/etc``, ``/usr/local/bin``, ``/var/log``.
    """
    text = token.strip().strip("\"'")
    # Strip a leading scheme-relative or drive marker, then take the first
    # path component.
    text = text.lstrip("/\\")
    first = text.split("/", 1)[0].split("\\", 1)[0].lower()
    return first in _POSIX_PROTECTED_ROOTS


def _under_system_root(path: Path) -> bool:
    """True when *path* lives inside an OS-owned tree (but is not the root)."""

    has_drive, parts = _windows_parts(path)
    if has_drive:
        if not parts:
            return False
        return parts[0].lower() in _WINDOWS_SYSTEM_TREES
    text = os.path.normcase(str(path)).replace("\\", "/")
    return any(text.startswith(prefix + "/") for prefix in _POSIX_PROTECTED_PREFIXES)


def _is_home_or_ancestor(path: Path) -> bool:
    try:
        home = Path.home().resolve()
    except (OSError, RuntimeError):
        return False
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        resolved = path
    return resolved == home or home.is_relative_to(resolved)


def _is_workspace_root_or_ancestor(path: Path, cwd: Path | None) -> bool:
    if cwd is None:
        return False
    try:
        workspace = Path(cwd).resolve()
    except (OSError, RuntimeError):
        return False
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        resolved = path
    return resolved == workspace or workspace.is_relative_to(resolved)


# ---------------------------------------------------------------------------
# Segment assessment
# ---------------------------------------------------------------------------

def _assess_deletion(
    program: str,
    args: list[str],
    cwd: Path | None,
) -> tuple[RiskLevel, list[str], list[Path]]:
    flags = _flags(args)
    recursive = bool(flags & {"r", "recursive", "s"})
    operands = _operands(args)
    reasons: list[str] = []
    targets: list[Path] = []

    if not operands:
        return RiskLevel.HIGH, ["deletion without an explicit target"], targets

    risk = RiskLevel.MEDIUM
    for operand in operands:
        # A wildcard that names the filesystem root, or a POSIX absolute
        # path under a protected system root, is always CRITICAL: it deletes
        # an OS-owned tree whose extent we cannot safely bound.
        if operand in {"*", ".*", "/*"} or _is_posix_protected_root(operand):
            reasons.append(f"{program} targets a protected root ('{operand}')")
            return RiskLevel.CRITICAL, reasons, targets

        target = _resolve_target(operand, cwd)
        if target is None:
            # An unresolvable destructive target cannot be scoped: fail closed
            # at HIGH rather than treating it as a harmless unknown.
            reasons.append(f"could not resolve deletion target '{operand}'")
            risk = max(risk, RiskLevel.HIGH, key=lambda level: level.rank)
            continue
        targets.append(target)

        if _is_filesystem_root(target):
            reasons.append(f"{program} targets a filesystem root ({target})")
            return RiskLevel.CRITICAL, reasons, targets
        if _is_home_or_ancestor(target):
            reasons.append(f"{program} targets the user home directory ({target})")
            return RiskLevel.CRITICAL, reasons, targets
        if _is_protected_system_path(target):
            reasons.append(f"{program} targets an OS-owned path ({target})")
            return RiskLevel.CRITICAL, reasons, targets
        if _is_workspace_root_or_ancestor(target, cwd):
            reasons.append(f"{program} targets the workspace root ({target})")
            return RiskLevel.CRITICAL, reasons, targets

        if _under_system_root(target):
            reasons.append(f"{program} targets a file inside an OS-owned tree ({target})")
            risk = max(risk, RiskLevel.HIGH, key=lambda level: level.rank)

        if recursive:
            reasons.append(f"recursive delete of {target}")
            risk = max(risk, RiskLevel.HIGH, key=lambda level: level.rank)

    return risk, reasons or [f"{program} deletes explicit files"], targets


def _assess_segment(
    segment: str,
    cwd: Path | None,
    *,
    piped_into: str | None,
    depth: int = 0,
) -> tuple[RiskLevel, list[str], list[Path], list[str], list[Path]]:
    """Assess one command segment.

    Returns (risk, reasons, targets, programs, redirection_targets).
    """

    if depth > 4:
        return RiskLevel.HIGH, ["nested shell wrapper too deep to inspect"], [], [], []

    tokens = _tokenize(segment)
    if not tokens:
        return RiskLevel.LOW, [], [], [], []

    reasons: list[str] = []
    redirections = _redirection_targets(segment, cwd)

    # Strip harmless prefixes; record privilege escalation.
    inheritance = RiskLevel.LOW
    while tokens and tokens[0].lower() in {
        "sudo", "doas", "runas", "nohup", "time", "command", "exec",
    }:
        if tokens[0].lower() in {"sudo", "doas", "runas"}:
            inheritance = RiskLevel.HIGH
            reasons.append(f"privilege escalation via {tokens[0]}")
        tokens = tokens[1:]
    if not tokens:
        return RiskLevel.HIGH, reasons or ["empty privileged command"], [], [], redirections

    program = _normalize_program(tokens[0])
    args = tokens[1:]

    # `env VAR=value cmd ...`
    if program == "env":
        while args and "=" in args[0]:
            args = args[1:]
        if args:
            program = _normalize_program(args[0])
            args = args[1:]

    # Nested shell wrappers: inspect the payload, never trust the wrapper.
    if program in SHELL_WRAPPERS:
        inner, wrapper_risk, wrapper_reason = _extract_wrapper_payload(program, args)
        if wrapper_reason:
            reasons.append(wrapper_reason)
        if inner is None:
            return (
                max(inheritance, wrapper_risk, key=lambda level: level.rank),
                reasons or [f"{program} invokes an opaque shell payload"],
                [], [program], redirections,
            )
        inner_risk, inner_reasons, inner_targets, inner_programs, inner_redirects = _assess_command(
            inner, cwd, depth=depth + 1
        )
        reasons.extend(inner_reasons)
        if wrapper_risk.rank > inner_risk.rank:
            inner_risk = wrapper_risk
        combined = max(inheritance, inner_risk, key=lambda level: level.rank)
        return combined, reasons, inner_targets, [program, *inner_programs], [*redirections, *inner_redirects]

    # Encoded / opaque PowerShell. Only PowerShell treats `-e`/`-enc`/`-EncodedCommand`
    # as an encoded-command flag; other tools (e.g. `node -e`) use `-e` for inline
    # script and are handled by the interpreter rule below.
    if program in {"powershell", "pwsh"} and any(
        arg.lower().startswith(("-encodedcommand", "-enc", "-e")) for arg in args
    ):
        reasons.append("PowerShell encoded command cannot be inspected")
        return RiskLevel.HIGH, reasons, [], [program], redirections

    if program in CODE_EVAL_PROGRAMS:
        reasons.append(f"{program} evaluates dynamic code")
        return RiskLevel.HIGH, reasons, [], [program], redirections

    if program in DOWNLOAD_PROGRAMS:
        if piped_into in {"sh", "bash", "zsh", "dash", "ksh", "pwsh", "powershell", "cmd", "iex", "invoke-expression"}:
            reasons.append(f"{program} output is piped directly into {piped_into}")
            return RiskLevel.HIGH, reasons, [], [program], redirections
        reasons.append(f"{program} performs network download")
        return RiskLevel.MEDIUM, reasons, [], [program], redirections

    if program == "dd":
        joined = " ".join(args).lower()
        if "of=" in joined:
            output = joined.split("of=", 1)[1].split()[0]
            target = _resolve_target(output, cwd)
            if output.startswith(("/dev/", "\\\\.\\", "\\\\?\\")) or (
                target is not None and (_is_filesystem_root(target) or _is_protected_system_path(target))
            ):
                reasons.append(f"dd writes directly to a device or root ({output})")
                return RiskLevel.CRITICAL, reasons, [target] if target else [], [program], redirections
            reasons.append(f"dd writes to {output}")
            return RiskLevel.HIGH, reasons, [target] if target else [], [program], redirections
        return RiskLevel.HIGH, ["dd operates on raw data"], [], [program], redirections

    # Filesystem creation wipes whatever was on the device/partition.
    if program.startswith("mkfs"):
        reasons.append(f"{program} reformats a filesystem")
        return RiskLevel.CRITICAL, reasons, [], [program], redirections

    if program in {"docker", "podman"}:
        host_mount = False
        for index, arg in enumerate(args):
            value = ""
            if arg in {"-v", "--volume", "--mount"} and index + 1 < len(args):
                value = args[index + 1]
            elif arg.startswith(("--volume=", "--mount=")):
                value = arg.split("=", 1)[1]
            if not value:
                continue
            source = value.split(":", 1)[0]
            if source in {"/", "\\"} or re.fullmatch(r"[A-Za-z]:[\\/]?", source):
                host_mount = True
            if "type=bind" in value and "source=/" in value:
                host_mount = True
        if host_mount or "--privileged" in args:
            reasons.append(f"{program} runs with host root access")
            return RiskLevel.HIGH, reasons, [], [program], redirections

    if program in DISK_DESTRUCTIVE_PROGRAMS:
        reasons.append(f"{program} can destroy disks or partitions")
        if program == "diskpart" and not any(
            arg.lower() in {"list", "detail"} for arg in args
        ):
            return RiskLevel.CRITICAL, reasons, [], [program], redirections
        if program == "format":
            return RiskLevel.CRITICAL, reasons, [], [program], redirections
        target = _resolve_target(_operands(args)[0], cwd) if _operands(args) else None
        targets = [target] if target else []
        return RiskLevel.CRITICAL, reasons, targets, [program], redirections

    if program in DELETE_PROGRAMS:
        risk, why, targets = _assess_deletion(program, args, cwd)
        return (
            max(inheritance, risk, key=lambda level: level.rank),
            reasons + why,
            targets,
            [program],
            redirections,
        )

    if program == "find":
        joined = " ".join(args).lower()
        if "-delete" in joined or "-exec" in joined:
            reasons.append("find performs deletion or executes a command")
            return RiskLevel.HIGH, reasons, [], [program], redirections
        return RiskLevel.LOW, [], [], [program], redirections

    if program == "xargs":
        inner = " ".join(args)
        if any(token in inner.lower() for token in ("rm ", "del ", "remove-item", "rd ", "erase ")):
            reasons.append("xargs forwards arguments to a destructive program")
            return RiskLevel.HIGH, reasons, [], [program], redirections
        return RiskLevel.MEDIUM, [], [], [program], redirections

    if program == "git":
        lowered = [arg.lower() for arg in args]
        if "clean" in lowered and any(flag.startswith("-") and "f" in flag for flag in lowered):
            reasons.append("git clean discards untracked files")
            return RiskLevel.HIGH, reasons, [], [program], redirections
        if "reset" in lowered and "--hard" in lowered:
            reasons.append("git reset --hard discards working-tree changes")
            return RiskLevel.HIGH, reasons, [], [program], redirections
        if "push" in lowered and any("force" in arg for arg in lowered):
            reasons.append("git push --force rewrites remote history")
            return RiskLevel.HIGH, reasons, [], [program], redirections
        if lowered and lowered[0] in {"status", "log", "diff", "show", "branch", "remote", "tag", "rev-parse", "describe"}:
            return max(inheritance, RiskLevel.LOW, key=lambda level: level.rank), reasons, [], [program], redirections
        return max(inheritance, RiskLevel.MEDIUM, key=lambda level: level.rank), reasons, [], [program], redirections

    if program in {"npm", "pnpm", "yarn", "pip", "pip3", "uv", "poetry", "cargo", "dotnet", "twine"}:
        lowered = [arg.lower() for arg in args]
        if any(word in lowered for word in ("publish", "upload", "deploy")):
            reasons.append(f"{program} publishes artifacts outside the workspace")
            return RiskLevel.HIGH, reasons, [], [program], redirections
        if any(word in lowered for word in ("install", "uninstall", "add", "remove")):
            reasons.append(f"{program} modifies dependencies")
            return RiskLevel.MEDIUM, reasons, [], [program], redirections
        return RiskLevel.LOW, reasons, [], [program], redirections

    if program in {"sc", "net", "reg", "schtasks", "bcdedit", "bootrec"}:
        reasons.append(f"{program} modifies system configuration")
        return RiskLevel.HIGH, reasons, [], [program], redirections

    if program in SYSTEM_STATE_PROGRAMS:
        lowered = [arg.lower() for arg in args]
        # Destroying the shadow copies is the ransomware recovery-prevention
        # step: it removes the only local way to restore the machine.
        if program == "vssadmin" and "delete" in lowered and "shadows" in lowered:
            reasons.append("vssadmin deletes volume shadow copies")
            return RiskLevel.CRITICAL, reasons, [], [program], redirections
        if lowered and lowered[0] in _READ_ONLY_VERBS:
            reasons.append(f"{program} reads system state")
            return max(inheritance, RiskLevel.MEDIUM, key=lambda level: level.rank), reasons, [], [program], redirections
        reasons.append(f"{program} changes system-level configuration")
        return max(inheritance, RiskLevel.HIGH, key=lambda level: level.rank), reasons, [], [program], redirections

    if program in FILE_COPY_PROGRAMS:
        lowered = [arg.lower() for arg in args]
        if program == "robocopy" and any(arg.startswith("/mir") for arg in lowered):
            reasons.append("robocopy /MIR mirrors a tree, deleting files missing from the source")
            return RiskLevel.HIGH, reasons, [], [program], redirections
        reasons.append(f"{program} writes or replaces files")
        return max(inheritance, RiskLevel.MEDIUM, key=lambda level: level.rank), reasons, [], [program], redirections

    # chmod/chown are handled before the generic PRIVILEGED_PROGRAMS branch so
    # recursive permission changes on a root are classified CRITICAL.
    if program in {"chmod", "chown"}:
        joined = " ".join(args)
        if re.search(r"(?:^|\s)(-R|--recursive)(?:\s|$)", joined) and re.search(r"\s(/|C:\\)\s*$", joined):
            reasons.append(f"{program} recursively rewrites permissions on a root")
            return RiskLevel.CRITICAL, reasons, [], [program], redirections
        reasons.append(f"{program} changes permissions")
        return RiskLevel.MEDIUM, reasons, [], [program], redirections

    if program in PRIVILEGED_PROGRAMS:
        reasons.append(f"{program} changes system state")
        return max(inheritance, RiskLevel.HIGH, key=lambda level: level.rank), reasons, [], [program], redirections

    if program in {"kill", "taskkill", "stop-process"}:
        return RiskLevel.MEDIUM, [f"{program} terminates processes"], [], [program], redirections

    # Interpreter inline code execution is arbitrary code evaluation. A common
    # development interpreter must not be treated as LOW merely because the
    # binary itself is ordinary; `python -c`, `node -e`, `perl -e`, etc. run
    # attacker-controlled code.
    if program in INTERPRETER_PROGRAMS and any(
        arg.lower() in CODE_EXECUTION_FLAGS for arg in args
    ):
        reasons.append(f"{program} executes inline code ({next(arg for arg in args if arg.lower() in CODE_EXECUTION_FLAGS)})")
        return RiskLevel.HIGH, reasons, [], [program], redirections

    if program in LOW_RISK_PROGRAMS:
        base = max(inheritance, RiskLevel.LOW, key=lambda level: level.rank)
        return base, reasons, [], [program], redirections

    # Unknown program: conservative, but not a hard failure.
    return (
        max(inheritance, RiskLevel.MEDIUM, key=lambda level: level.rank),
        reasons or [f"unrecognized program '{program}'"],
        [],
        [program],
        redirections,
    )


def _extract_wrapper_payload(
    program: str,
    args: list[str],
) -> tuple[str | None, RiskLevel, str | None]:
    """Return (inner command, base risk, reason) for a shell wrapper."""

    joined = " ".join(args)
    if program in {"powershell", "pwsh"}:
        for flag in ("-encodedcommand", "-enc", "-e"):
            if any(arg.lower() == flag or arg.lower().startswith(flag + " ") for arg in args) or flag in joined.lower():
                return None, RiskLevel.HIGH, "encoded PowerShell payload"
        lowered = [arg.lower() for arg in args]
        for flag in ("-command", "-c"):
            if flag in lowered:
                index = lowered.index(flag)
                inner = " ".join(args[index + 1:]).strip()
                return (inner or None), RiskLevel.MEDIUM, None
        if args and not args[0].startswith("-"):
            return " ".join(args), RiskLevel.MEDIUM, None
        return None, RiskLevel.HIGH, "PowerShell invoked without an inspectable command"

    if program in {"bash", "sh", "zsh", "dash", "fish", "ksh"}:
        for index, arg in enumerate(args):
            if arg in {"-c", "-lc", "-ic"}:
                inner = " ".join(args[index + 1:]).strip()
                return (inner or None), RiskLevel.MEDIUM, None
        if args and not args[0].startswith("-"):
            # `bash script.sh` — the script body is not inspectable here.
            return None, RiskLevel.MEDIUM, "shell runs an external script"
        return None, RiskLevel.LOW, None

    if program == "cmd":
        for flag in ("/c", "/k"):
            for index, arg in enumerate(args):
                if arg.lower() == flag:
                    inner = " ".join(args[index + 1:]).strip()
                    return (inner or None), RiskLevel.MEDIUM, None
        return None, RiskLevel.LOW, None

    if program == "wsl":
        return " ".join(args), RiskLevel.MEDIUM, "WSL command"

    return " ".join(args), RiskLevel.MEDIUM, None


def _redirection_targets(segment: str, cwd: Path | None) -> list[Path]:
    """Files this segment writes to via `>` / `>>` redirection."""

    targets: list[Path] = []
    for match in re.finditer(r"(?<![<>\d])(?:\d?>>?|&>)\s*([^\s;&|]+)", segment):
        raw = match.group(1).strip().strip("\"'")
        if not raw or raw.lower() in _SAFE_REDIRECT_TARGETS or raw.startswith("&"):
            continue
        resolved = _resolve_target(raw, cwd)
        if resolved is not None:
            targets.append(resolved)
    return targets


def _assess_command(
    command: str,
    cwd: Path | None,
    *,
    depth: int = 0,
) -> tuple[RiskLevel, list[str], list[Path], list[str], list[Path]]:
    risk = RiskLevel.LOW
    reasons: list[str] = []
    targets: list[Path] = []
    programs: list[str] = []
    redirections: list[Path] = []

    segments = split_command_segments(command)
    for index, segment in enumerate(segments):
        piped_into = None
        if index + 1 < len(segments):
            next_tokens = _tokenize(segments[index + 1])
            if next_tokens:
                piped_into = _normalize_program(next_tokens[0])
        seg_risk, seg_reasons, seg_targets, seg_programs, seg_redirects = _assess_segment(
            segment, cwd, piped_into=piped_into, depth=depth
        )
        if seg_risk.rank > risk.rank:
            risk = seg_risk
        reasons.extend(reason for reason in seg_reasons if reason not in reasons)
        targets.extend(target for target in seg_targets if target not in targets)
        programs.extend(program for program in seg_programs if program not in programs)
        redirections.extend(path for path in seg_redirects if path not in redirections)

    # A shell that consumes piped input executes that input as a script:
    # arbitrary code execution, never lower than HIGH. `echo ... | bash`,
    # `cat payload | sh`, `curl ... | powershell` all run attacker-controlled
    # code through the shell.
    if len(segments) > 1:
        last_tokens = _tokenize(segments[-1])
        if last_tokens and _normalize_program(last_tokens[0]) in SHELL_WRAPPERS:
            risk = max(risk, RiskLevel.HIGH, key=lambda level: level.rank)
            reasons.append(
                f"piped input executed by shell ({last_tokens[0]})"
            )

    # A redirection outside the workspace writes there. Writing into an
    # OS-owned tree is CRITICAL; any other out-of-workspace write is HIGH.
    if cwd is not None:
        for path in redirections:
            try:
                inside = path.resolve().is_relative_to(Path(cwd).resolve())
            except (OSError, ValueError):
                inside = False
            if not inside:
                if _is_protected_system_path(path) or _under_system_root(path):
                    reasons.append(f"redirection writes to an OS-owned path ({path})")
                    risk = RiskLevel.CRITICAL
                else:
                    reasons.append(f"redirection writes outside the workspace ({path})")
                    risk = max(risk, RiskLevel.HIGH, key=lambda level: level.rank)

    return risk, reasons, targets, programs, redirections


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def assess_command(command: str, cwd: Path | str | None = None) -> CommandAssessment:
    """Classify *command* and return the full enforcement assessment."""

    if not command or not command.strip():
        return CommandAssessment(risk=RiskLevel.LOW, reasons=("empty command",))

    resolved_cwd = Path(cwd) if cwd is not None else None
    risk, reasons, targets, programs, redirections = _assess_command(
        command, resolved_cwd
    )
    return CommandAssessment(
        risk=risk,
        reasons=tuple(reasons),
        targets=tuple(targets),
        programs=tuple(programs),
        redirections=tuple(redirections),
        referenced=tuple(_collect_referenced(command, resolved_cwd)),
        requires_approval=risk in {RiskLevel.HIGH, RiskLevel.CRITICAL},
        denied=risk is RiskLevel.CRITICAL,
    )


def classify_risk(command: str, cwd: Path | str | None = None) -> RiskLevel:
    """Classify a command's risk level.

    Kept as the stable public entry point used by the bash and terminal tools.
    """

    return assess_command(command, cwd).risk


def is_critical_command(command: str, cwd: Path | str | None = None) -> bool:
    return assess_command(command, cwd).risk is RiskLevel.CRITICAL


def protection_reason(command: str, cwd: Path | str | None = None) -> str | None:
    """A one-line explanation when a command is denied, else None."""

    assessment = assess_command(command, cwd)
    if not assessment.denied:
        return None
    detail = "; ".join(assessment.reasons) or "destructive operation"
    return f"Blocked (critical risk): {detail}"


def detect_shell(command: str, cwd: Path | str | None = None) -> str:
    """Detect the shell type a command is written for.

    Returns the lowercase shell name used by ``ToolConfirmation.shell_type``.
    Never modifies the command string.
    """

    lowered = command.lower().strip()
    words = lowered.split()
    first_word = words[0] if words else ""

    if re.match(r"^[a-z]+-[a-z]+$", first_word):
        return "powershell"

    ps_cmds = {
        "invoke-webrequest", "invoke-restmethod", "get-process",
        "stop-process", "get-service", "set-executionpolicy",
        "import-module", "export-csv", "convertto-json",
        "get-childitem", "get-content", "set-content",
        "new-item", "remove-item", "copy-item", "move-item",
        "get-command", "get-help", "get-member",
        "where-object", "foreach-object", "select-object",
        "write-host", "write-output", "write-error",
        "test-connection", "test-path",
        "start-process", "get-eventlog", "get-wmiobject",
    }
    if first_word in ps_cmds:
        return "powershell"

    if cwd:
        cwd_str = str(cwd)
        if "wsl" in cwd_str.lower() or cwd_str.startswith("//wsl$"):
            return "wsl_bash"

    cmd_cmds = {
        "dir", "cls", "copy", "del", "erase", "ren", "type", "vol",
        "tasklist", "taskkill", "ipconfig", "netstat", "sfc",
        "chkdsk", "diskpart", "reg", "net", "sc", "shutdown",
    }
    if first_word in cmd_cmds:
        return "cmd"

    return "linux_bash"


__all__ = [
    "RiskLevel",
    "CommandAssessment",
    "assess_command",
    "classify_risk",
    "is_critical_command",
    "protection_reason",
    "detect_shell",
    "split_command_segments",
    "DELETE_PROGRAMS",
    "DISK_DESTRUCTIVE_PROGRAMS",
    "READ_PROGRAMS",
    "FILE_COPY_PROGRAMS",
    "SYSTEM_STATE_PROGRAMS",
]
