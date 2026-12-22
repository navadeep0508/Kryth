"""Batch file creation with model-aware limits and protected-file guards.

``multi_write`` writes several files in one call so a step is not spent per
file. The batch size comes from :class:`ModelCapabilities`, never from a model
name, and protected config/style files cannot be replaced blind: the agent
must ``read_file`` them in this session first and then use ``edit_file``.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from tools.base import FileDiff, Tool, ToolConfirmation, ToolInvocation, ToolKind, ToolResult
from tools.core.code_integrity import CodeIntegrityValidator
from utils.paths import ensure_parent_dir


class MultiWriteFile(BaseModel):
    path: str = Field(..., description="Path to the file, relative to the workspace or absolute.")
    content: str = Field(..., description="Complete content of the file.")
    overwrite: bool = Field(
        False,
        description="Explicitly allow replacing an existing file. Never use it for config or "
        "global stylesheet files.",
    )


class MultiWriteParams(BaseModel):
    files: list[MultiWriteFile] = Field(
        ...,
        min_length=1,
        description="Files to write in this batch. Respect the batch limit in the prompt.",
    )


class MultiWriteTool(Tool):
    name = "multi_write"
    description = (
        "Write up to a small batch of files in one call, in the order given. "
        "Use it for new files that belong together (for example a types file "
        "and the components that import it). It refuses to overwrite an "
        "existing package.json, tsconfig.json, next.config.*, tailwind.config.* "
        "or globals.css unless that file was read in this session; use "
        "read_file then edit_file for those. Nothing is written unless every "
        "file in the batch passes validation."
    )
    kind = ToolKind.WRITE
    schema = MultiWriteParams

    def capabilities(self):
        # Imported lazily: the harness package imports the agent package, and
        # the tool registry must stay importable during that first pass.
        from agent.harness.capabilities import ModelCapabilities

        return ModelCapabilities.from_config(self.config)

    def affected_paths(self, invocation: ToolInvocation) -> list[Path]:
        paths: list[Path] = []
        for entry in invocation.params.get("files") or []:
            if not isinstance(entry, dict):
                continue
            raw = entry.get("path")
            if not isinstance(raw, str) or not raw:
                continue
            try:
                paths.append(invocation.resolve_path(raw))
            except Exception:
                from utils.paths import resolve_unrestricted_path

                try:
                    paths.append(resolve_unrestricted_path(invocation.cwd, raw))
                except (OSError, ValueError):
                    continue
        return paths

    def _plan(self, invocation: ToolInvocation) -> tuple[list[tuple[Path, str, bool]], str | None]:
        from agent.harness.environment import is_protected_file, protected_file_kind
        from agent.harness.session_state import was_file_read

        params = MultiWriteParams(**invocation.params)
        capabilities = self.capabilities()
        limit = capabilities.max_multi_write_files
        if len(params.files) > limit:
            return [], (
                f"multi_write accepts at most {limit} files per call for this "
                f"model tier ({capabilities.tier}); {len(params.files)} were "
                "given. Split the batch into smaller calls that respect the "
                "import order: types and data first, then components."
            )

        planned: list[tuple[Path, str, bool]] = []
        seen: set[str] = set()
        for entry in params.files:
            path = invocation.resolve_path(entry.path)
            key = str(path).lower()
            if key in seen:
                return [], f"multi_write given the same path twice: {path}"
            seen.add(key)
            if path.exists() and not entry.overwrite:
                return [], (
                    f"{path} already exists. Set overwrite=true to replace it, or "
                    "use read_file then edit_file for a partial change."
                )
            if path.exists() and is_protected_file(path) and not was_file_read(invocation.cwd, path):
                kind = protected_file_kind(path) or "config"
                return [], (
                    f"Refused: multi_write cannot overwrite the protected {kind} "
                    f"file {path} before reading it. Call read_file on {path} "
                    "first, then change it with edit_file. Keep the existing "
                    "framework and Tailwind declarations."
                )
            planned.append((path, entry.content, path.exists()))
        return planned, None

    async def get_confirmation(self, invocation: ToolInvocation) -> ToolConfirmation:
        planned, error = self._plan(invocation)
        paths = [path for path, _content, _exists in planned]
        diffs = None
        if planned:
            path, content, exists = planned[0]
            old = ""
            if exists:
                try:
                    old = path.read_text(encoding="utf-8")
                except OSError:
                    old = ""
            diffs = FileDiff(
                path=path,
                old_content=old,
                new_content=content,
                is_new_file=not exists,
            )
        description = (
            f"Write {len(planned)} files: " + ", ".join(str(p) for p in paths)
            if planned
            else f"multi_write refused: {error}"
        )
        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=description,
            diff=diffs,
            affected_paths=paths,
            is_dangerous=bool(error),
        )

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        planned, error = self._plan(invocation)
        if error:
            return ToolResult.error_result(
                error,
                metadata={
                    "protected_file_guard": "read required" in error,
                    "batch_limit": "at most" in error,
                },
            )

        validator = CodeIntegrityValidator(invocation.cwd)
        reports: list[dict] = []
        for path, content, exists in planned:
            report = validator.validate_write(path, content, allow_overwrite=exists)
            if not report.is_valid:
                messages = [issue.message for issue in report.errors]
                return ToolResult.error_result(
                    f"Nothing was written. {path} failed validation:\n" + "\n".join(messages),
                    metadata={"path": str(path), "integrity_report": report.to_dict()},
                )
            reports.append(report.to_dict())

        written: list[str] = []
        for path, content, exists in planned:
            try:
                ensure_parent_dir(path)
                path.write_text(content, encoding="utf-8")
            except OSError as exc:
                return ToolResult.error_result(
                    f"Failed to write {path}: {exc}. Files already written: "
                    + (", ".join(written) if written else "none"),
                    metadata={"paths": written},
                )
            verify = validator.verify_write(path, content)
            if not verify.is_valid:
                messages = [issue.message for issue in verify.errors]
                return ToolResult.error_result(
                    f"Read-back verification failed for {path}:\n" + "\n".join(messages),
                    metadata={"path": str(path), "integrity_report": verify.to_dict()},
                )
            try:
                from agent.harness.session_state import (
                    mark_file_created,
                    mark_file_modified,
                    record_added_lines,
                    record_file_snapshot,
                )

                record_file_snapshot(invocation.cwd, path, content)
                mark_file_modified(invocation.cwd, path)
                if not exists:
                    mark_file_created(invocation.cwd, path)
                record_added_lines(invocation.cwd, path, content.splitlines())
            except Exception:
                pass
            written.append(str(path))

        lines = [f"Wrote {len(written)} files:"]
        lines.extend(f"- {path}" for path in written)
        return ToolResult.success_result(
            "\n".join(lines),
            metadata={
                "paths": written,
                "files_written": len(written),
                "integrity_reports": reports,
            },
        )


__all__ = ["MultiWriteFile", "MultiWriteParams", "MultiWriteTool"]
