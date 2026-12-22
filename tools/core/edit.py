from __future__ import annotations

import difflib
import re
from pathlib import Path

from tools.base import FileDiff, Tool, ToolConfirmation, ToolInvocation, ToolKind, ToolResult
from pydantic import BaseModel, Field

from tools.core.code_integrity import CodeIntegrityValidator
from utils.paths import ensure_parent_dir

LARGE_DELETE_RATIO = 0.40
NON_TRIVIAL_LINE_COUNT = 30
_CLOSEST_MATCH_MIN_RATIO = 0.40

_TRUNCATION_PLACEHOLDER_RE = re.compile(
    r"(?://|#|/\*|<!--)\s*\.{3}\s*(existing|rest of|rest)\b"
    r"|\.{3}\s*(existing|rest of)\s+(code|file)"
    r"|rest of (the )?(code|file)\s+(remains\s+)?(unchanged|omitted)",
    re.IGNORECASE,
)


def truncation_refusal(
    path: Path | str,
    old_content: str,
    new_content: str,
    *,
    allow_large_delete: bool = False,
) -> tuple[str, dict[str, object]] | None:
    """Return ``(message, metadata)`` when a write looks truncated.

    Shared by ``edit`` and ``write`` so a full overwrite cannot bypass the
    guard that protects partial edits.
    """
    if allow_large_delete:
        return None

    placeholder = _TRUNCATION_PLACEHOLDER_RE.search(new_content or "")
    if placeholder:
        return (
            f"Refused: the new text contains a truncation placeholder "
            f"('{placeholder.group(0).strip()}'). Write the real code, or set "
            "allow_large_delete=true only if the user asked for a stub.",
            {"path": str(path), "truncation_placeholder": True},
        )

    old_lines = len(old_content.splitlines())
    new_lines = len(new_content.splitlines())
    if old_lines > NON_TRIVIAL_LINE_COUNT and new_lines < old_lines:
        deleted = old_lines - new_lines
        if deleted > old_lines * LARGE_DELETE_RATIO:
            percent = int((deleted / old_lines) * 100)
            return (
                f"Refused: this change deletes {deleted} of {old_lines} lines "
                f"({percent}%). That usually means the file was truncated. "
                "Make a smaller edit, or pass allow_large_delete=true when the "
                "user really asked for that removal.",
                {
                    "path": str(path),
                    "large_delete": True,
                    "deleted_lines": deleted,
                    "old_lines": old_lines,
                },
            )
    return None


class EditParams(BaseModel):
    path: str = Field(
        ...,
        description='Path to the file to edit (relative to working directory) or an absolute path.'
    )
    old_string: str = Field(
        "",
        description='The exact text to find and replace; it must match exactly, including all whitespace and indentation. For new files, this should be empty.'
    )
    new_string: str = Field(
        ...,
        description='The text to replace old_string with. Can be empty to delete.'
    )
    replace_all: bool = Field(
        False,
        description='Replace all occurrences of old_string default is false'
    )
    allow_large_delete: bool = Field(
        False,
        description=(
            "Explicitly allow removing more than 40% of a file with more than "
            "30 lines. Use only when the user asked for that removal."
        ),
    )
    user_adjusted: bool = Field(
        False,
        description='Whether the user edited the proposed content before approval.'
    )


class EditTool(Tool):
    name = "edit"
    description = (
        "Edit a file by replacing text. Read the file first with `read` and copy "
        "`old_string` exactly from that output, including whitespace. If it does "
        "not match, the error shows the closest current snippet with line "
        "numbers; copy that. Large deletions and truncation placeholders such as "
        "`// ... existing code` are refused unless `allow_large_delete=true`."
    )
    kind = ToolKind.WRITE
    schema = EditParams  # type: ignore

    async def get_confirmation(self, invocation: ToolInvocation) -> ToolConfirmation:
        params = EditParams(**invocation.params)
        path = invocation.resolve_path(params.path)

        is_new_file = not path.exists()

        if is_new_file:
            diff = FileDiff(
                path=path,
                old_content='',
                new_content=params.new_string,
                is_new_file=True,
            )

            return ToolConfirmation(
                tool_name=self.name,
                params=invocation.params,
                description=f"Create file: {path}",
                diff=diff,
                affected_paths=[path],
            )

        try:
            old_content = path.read_text(
                encoding='utf-8'
            )
        except OSError:
            old_content = ""

        if params.replace_all:
            new_content = old_content.replace(
                params.old_string,
                params.new_string
            )
        else:
            new_content = old_content.replace(
                params.old_string,
                params.new_string,
                1
            )

        diff = FileDiff(
            path=path,
            old_content=old_content,
            new_content=new_content,
        )

        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=f"Edit file: {path}",
            diff=diff,
            affected_paths=[path],
            is_dangerous=False,
        )

    async def execute(
            self,
            invocation: ToolInvocation
    ) -> ToolResult:

        params = EditParams(**invocation.params)
        path = invocation.resolve_path(params.path)

        validator = CodeIntegrityValidator(invocation.cwd)
        pre_report = None

        if not path.exists():
            if params.old_string:
                return ToolResult.error_result(
                    f'File does not exist: {path}. To create a new file, use an empty old_string.'
                )

            ensure_parent_dir(path)
            path.write_text(params.new_string, encoding='utf-8')

            line_count = len(params.new_string.splitlines())
            self._record_after_write(path, invocation, params.new_string, new_file=True)

            return ToolResult.success_result(
                f'Created: {path} {line_count} lines',
                diff=FileDiff(
                    path=path,
                    old_content="",
                    new_content=params.new_string,
                    is_new_file=True,
                ),
                metadata = {
                    'path': str(path),
                    'is_new_file': True,
                    'lines': line_count
                }
            )

        # Capture file signature before reading for optimistic concurrency control.
        _before_stat = path.stat()
        old_content = path.read_text(encoding='utf-8')

        # Staleness guard: an edit must be based on content the agent has seen.
        stale_error = self._staleness_error(invocation, path, old_content)
        if stale_error is not None:
            return stale_error

        if not params.old_string:
            return ToolResult.error_result(
                'old_string is empty but file exists. Provide old_string to edit, or use write to overwrite the file.'
            )

        occurrence_count = old_content.count(params.old_string)

        if occurrence_count == 0:
            return self._no_match_error(params.old_string, old_content, path)

        if occurrence_count > 1 and not params.replace_all:
            return ToolResult.error_result(
                f"old_string found {occurrence_count} times in {path}. "
                f"Either: \n"
                f"1. Provide more context to make the match unique or\n"
                f"2. Set replace_all=true to replace all occurrences",
                metadata={
                    "occurrence_count": occurrence_count,
                },
            )

        if params.replace_all:
            new_content = old_content.replace(params.old_string, params.new_string)
            replace_count = occurrence_count
        else:
            new_content = old_content.replace(params.old_string, params.new_string, 1)
            replace_count = 1

        if new_content == old_content:
            return ToolResult.error_result(
                "No change made - old_string equals new_string"
            )

        truncation_error = self._truncation_error(
            path, old_content, new_content, params
        )
        if truncation_error is not None:
            return truncation_error

        # Code integrity validation: syntax and import sanity of the result.
        # It runs after the harness guards, so the model gets the actionable
        # staleness/fuzzy/truncation message first.
        pre_report = validator.validate_edit(path, params.old_string, params.new_string)
        if not pre_report.is_valid:
            error_msgs = [i.message for i in pre_report.errors]
            return ToolResult.error_result(
                "Code integrity check failed:\n" + "\n".join(error_msgs),
                metadata={
                    "integrity_report": pre_report.to_dict(),
                    "path": str(path),
                },
            )

        # Optimistic concurrency: verify the file hasn't changed since we read it.
        _after_stat = path.stat()
        if (_after_stat.st_mtime_ns, _after_stat.st_size) != (_before_stat.st_mtime_ns, _before_stat.st_size):
            return ToolResult.error_result(
                f"File {path} was modified by another process since it was read. "
                f"Re-read the file and retry the edit.",
                metadata={"conflict": True, "path": str(path)},
            )

        try:
            path.write_text(new_content, encoding="utf-8")
        except IOError as e:
            return ToolResult.error_result(f"failed to write file: {e}")

        # Code integrity validation: read-back verification after editing.
        post_report = validator.verify_write(path, new_content)
        if not post_report.is_valid:
            error_msgs = [i.message for i in post_report.errors]
            return ToolResult.error_result(
                "Read-back verification failed:\n" + "\n".join(error_msgs),
                metadata={
                    "integrity_report": post_report.to_dict(),
                    "path": str(path),
                },
            )

        old_lines = len(old_content.splitlines())
        new_lines = len(new_content.splitlines())
        line_diff = new_lines - old_lines

        diff_msg = ""

        if line_diff > 0:
            diff_msg = f" (+{line_diff} lines)"
        elif line_diff < 0:
            diff_msg = f" ({line_diff} lines)"

        self._record_after_write(path, invocation, new_content, new_file=False)

        output_msg = f"Edited {path}: replaced {replace_count} occurrence(s){diff_msg}"
        if getattr(params, "user_adjusted", False):
            output_msg += " (user-adjusted content applied)"
        return ToolResult.success_result(
            output_msg,
            diff=FileDiff(path=path, old_content=old_content, new_content=new_content),
            expected_state_verified=True,
            metadata={
                "path": str(path),
                "replaced_count": replace_count,
                "line_diff": line_diff,
                "integrity_report": pre_report.to_dict(),
            },
        )

    # -- guards ------------------------------------------------------------

    def _staleness_error(
        self,
        invocation: ToolInvocation,
        path: Path,
        current_content: str,
    ) -> ToolResult | None:
        from agent.harness.session_state import file_snapshot, was_file_read

        if not was_file_read(invocation.cwd, path):
            return ToolResult.error_result(
                f"{path} has not been read in this session. Call `read` on it "
                "first, then copy `old_string` exactly from that output. Do not "
                "rewrite the whole file to work around this.",
                metadata={"path": str(path), "read_required": True},
            )

        snapshot = file_snapshot(invocation.cwd, path)
        if snapshot is not None and not snapshot.matches(current_content):
            return ToolResult.error_result(
                f"{path} changed since it was last read by this session. Re-read "
                "it with `read` and retry the edit against the current content.",
                metadata={"path": str(path), "stale": True, "conflict": True},
            )
        return None

    def _truncation_error(
        self,
        path: Path,
        old_content: str,
        new_content: str,
        params: EditParams,
    ) -> ToolResult | None:
        refusal = truncation_refusal(
            path,
            old_content,
            new_content,
            allow_large_delete=params.allow_large_delete,
        )
        if refusal is None:
            return None
        message, metadata = refusal
        return ToolResult.error_result(message, metadata=metadata)

    def _record_after_write(
        self,
        path: Path,
        invocation: ToolInvocation,
        content: str,
        *,
        new_file: bool,
    ) -> None:
        try:
            from agent.harness.session_state import (
                mark_file_created,
                mark_file_modified,
                record_added_lines,
                record_file_snapshot,
            )

            record_file_snapshot(invocation.cwd, path, content)
            mark_file_modified(invocation.cwd, path)
            if new_file:
                mark_file_created(invocation.cwd, path)
            record_added_lines(invocation.cwd, path, content.splitlines())
        except Exception:
            pass

    def _no_match_error(self, old_string: str, content: str, path: Path) -> ToolResult:
        error_msg = f"old_string not found in {path}."

        closest = self._closest_block(old_string, content, path)
        if closest is not None:
            return ToolResult.error_result(
                error_msg + "\n\n" + closest,
                metadata={"path": str(path), "fuzzy_hint": True},
            )

        lines = content.splitlines()

        partial_matches = []
        search_terms = old_string.split()[:5]

        if search_terms:
            first_term = search_terms[0]
            for i, line in enumerate(lines, 1):
                if first_term in line:
                    partial_matches.append((i, line.strip()[:80]))
                    if len(partial_matches) >= 3:
                        break

        if partial_matches:
            error_msg += "\n\nPossible similar lines:"
            for line_num, line_preview in partial_matches:
                error_msg += f"\n  Line {line_num}: {line_preview}"
            error_msg += "\n\nMake sure old_string matches exactly (including whitespace and indentation)."
        else:
            error_msg += (
                " Make sure the text matches exactly, including:\n"
                "- All whitespace and indentation\n"
                "- Line breaks\n"
                "- Any invisible characters\n"
                "Try re-reading the file using read tool and then editing."
            )

        return ToolResult.error_result(error_msg, metadata={"path": str(path)})

    @staticmethod
    def _closest_block(old_string: str, content: str, path: Path) -> str | None:
        """Find the closest current snippet and show it with line numbers."""
        old_lines = old_string.splitlines()
        file_lines = content.splitlines()
        if not old_lines or not file_lines:
            return None

        size = max(1, len(old_lines))
        step = max(1, len(file_lines) // 1500)
        best_ratio = 0.0
        best_start = 0
        best_score = (0.0, 0)
        first_expected = (old_lines[0].strip() if old_lines else "")
        matcher = difflib.SequenceMatcher(None)
        matcher.set_seq2(old_lines)
        for start in range(0, max(1, len(file_lines) - size + 1), step):
            window = file_lines[start : start + size]
            matcher.set_seq1(window)
            ratio = matcher.quick_ratio()
            if ratio < best_ratio:
                continue
            ratio = matcher.ratio()
            # Prefer a window whose first line is the line the model meant;
            # equal ratios otherwise pick a snippet that drops the last line.
            anchored = 1 if window and first_expected and window[0].strip() == first_expected else 0
            score = (round(ratio, 4), anchored)
            if score > best_score:
                best_score = score
                best_ratio = ratio
                best_start = start

        if best_ratio < _CLOSEST_MATCH_MIN_RATIO:
            return None

        end = min(len(file_lines), best_start + size)
        snippet = file_lines[best_start:end]
        numbered = "\n".join(
            f"{best_start + offset + 1:6}|{line}" for offset, line in enumerate(snippet)
        )

        expected_diff = "".join(
            difflib.unified_diff(
                old_lines,
                snippet,
                fromfile="your old_string",
                tofile=f"current {path.name} lines {best_start + 1}-{end}",
                lineterm="",
                n=1,
            )
        )

        parts = [
            f"Closest match: {path}:{best_start + 1}-{end} "
            f"({int(best_ratio * 100)}% similar). Copy this snippet exactly:",
            numbered,
        ]
        if expected_diff:
            parts.append("Differences (yours vs current):")
            parts.append("\n".join(expected_diff.splitlines()[:20]))
        parts.append(
            "Set old_string to text copied from the snippet above, including "
            "whitespace. Do not rewrite the whole file."
        )
        return "\n\n".join(parts)
