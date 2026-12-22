from client.response import TokenUsage
from config.config import Config
from prompts import get_system_prompt
from dataclasses import dataclass, field
from tools.base import Tool
from utils.text import count_tokens
from utils.text import estimate_request_tokens, truncate_text
from typing import Any
from datetime import datetime
from uuid import uuid4
from config.loader import get_data_dir

EMPTY_TOOL_OUTPUT = "(no output)"

INTERRUPTED_TOOL_OUTPUT = "[interrupted before this tool ran]"

@dataclass
class MessageItem:
    role: str
    content: str
    token_count: int | None = None
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    images: list[dict[str, str]] = field(default_factory=list)
    pruned_at: datetime | None = None
    reasoning: str = ""

    def to_storage(self) -> dict[str, Any]:
        """The full item, including bookkeeping the model never sees."""
        payload = {
            "role": self.role,
            "content": self.content,
            "token_count": self.token_count,
            "tool_call_id": self.tool_call_id,
            "tool_calls": self.tool_calls,
            "pruned_at": self.pruned_at.isoformat() if self.pruned_at else None,
        }
        if self.reasoning:
            payload["reasoning"] = self.reasoning
        return payload

    @classmethod
    def from_storage(cls, data: dict[str, Any]) -> "MessageItem":
        pruned_at = data.get("pruned_at")
        if isinstance(pruned_at, str):
            try:
                pruned_at = datetime.fromisoformat(pruned_at)
            except ValueError:
                pruned_at = None
        else:
            pruned_at = None

        return cls(
            role=str(data.get("role", "user")),
            content=str(data.get("content") or ""),
            token_count=data.get("token_count"),
            tool_call_id=data.get("tool_call_id"),
            tool_calls=list(data.get("tool_calls") or []),
            pruned_at=pruned_at,
            reasoning=str(data.get("reasoning") or data.get("reasoning_content") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
           "role": self.role
        }

        if self.tool_call_id:
            result['tool_call_id'] = self.tool_call_id
        
        if self.tool_calls:
            result['tool_calls'] = self.tool_calls

        if self.role == 'tool':
            result['content'] = self.content or EMPTY_TOOL_OUTPUT
        elif self.role == 'user' and self.images:
            parts: list[dict[str, Any]] = []
            if self.content:
                parts.append({"type": "text", "text": self.content})
            for img in self.images:
                url = img.get("data_url")
                if isinstance(url, str) and url.startswith("data:image/"):
                    parts.append({"type": "image_url", "image_url": {"url": url}})
            result['content'] = parts if parts else (self.content or "")
        elif self.content:
            result['content'] = self.content

        return result

class ContextManager:

    PRUNE_PROTECT_TOKENS = 40_000
    PRUNE_MINIMUM_TOKENS = 20_000

    def __init__(
            self,
            config: Config,
            user_memory: str | None,
            tools: list[Tool] | None = None,
            ) -> None:
        self._user_memory = user_memory
        self._tools = tools
        self._capabilities = config.model_capabilities
        self._project_environment: str | None = None
        self._pinned_state: str | None = None
        self._system_prompt = self._build_system_prompt(config, user_memory, tools)
        self._task_context: str | None = None
        self._repo_map: str | None = None
        self.config = config
        self._model_name = self.config.model_name
        self._messages: list[MessageItem] = []
        self._latest_usage = TokenUsage()
        self._total_usage = TokenUsage()

    def _build_system_prompt(
        self,
        config: Config,
        user_memory: str | None,
        tools: list[Tool] | None,
    ) -> str:
        return get_system_prompt(
            config,
            user_memory,
            tools,
            capabilities=self._capabilities,
            project_environment=self._project_environment,
        )

    def refresh_system_prompt(self, tools: list[Tool] | None = None) -> None:
        """Rebuild the system prompt after dynamic config, tool, or skill changes."""
        if tools is not None:
            self._tools = tools
        self._system_prompt = self._build_system_prompt(
            self.config, self._user_memory, self._tools
        )

    def set_project_environment(self, block: str | None) -> None:
        """Inject the pre-write project fingerprint into the system prompt."""
        if block == self._project_environment:
            return
        self._project_environment = block
        self.refresh_system_prompt()

    @property
    def project_environment(self) -> str | None:
        return self._project_environment

    def set_pinned_state(self, block: str | None) -> None:
        """State that must survive rolling compaction (goal, files, last error)."""
        self._pinned_state = block

    def set_user_memory(self, user_memory: str | None) -> None:
        """Replace the memory injected into the system prompt.

        Call ``refresh_system_prompt`` afterwards to put the new memory into
        the prompt that is actually sent to the model.
        """
        self._user_memory = user_memory
    
    def add_user_message(
        self,
        content: str,
        images: list[dict[str, str]] | None = None,
    ):
        valid_images = [
            {"name": str(img.get("name") or "image"), "data_url": str(img["data_url"])}
            for img in (images or [])
            if isinstance(img, dict) and isinstance(img.get("data_url"), str) and img["data_url"].startswith("data:image/")
        ]
        item = MessageItem(
            role = 'user', 
            content = content,
            token_count=count_tokens(content, self._model_name) + len(valid_images) * 256,
            images=valid_images,
        )

        self._messages.append(item)
    
    def add_assistant_message(
            self, 
            content: str, 
            tool_calls: list[dict[str, Any]] | None = None,
            reasoning: str | None = None,
            ) -> None:
        item = MessageItem(
            role = 'assistant', 
            content = content or "",
            token_count=count_tokens(
                content or "",
                self._model_name
            ),
            tool_calls=tool_calls or [],
            reasoning=(reasoning or "")[:32000],
        )

        self._messages.append(item)
    
    def clear(self) -> None:
        self._messages.clear()
        self._latest_usage = TokenUsage()

    @property
    def history(self) -> list[MessageItem]:
        """The conversation, system prompt excluded."""
        return list(self._messages)

    @property
    def message_count(self) -> int:
        return len(self._messages)

    def export_messages(self) -> list[dict[str, Any]]:
        return [item.to_storage() for item in self._messages]

    def restore_messages(self, messages: list[dict[str, Any]]) -> int:
        """Replace the conversation with a saved one.

        The system prompt is deliberately not restored: it is rebuilt from the
        current config and tool set, so a resumed session picks up whatever has
        changed since it was saved.
        """

        self._messages = [MessageItem.from_storage(item) for item in messages]
        self.answer_dangling_tool_calls()

        # There is no provider usage report for a restored transcript, so the
        # stored token counts stand in. Pruning and compaction both read this.
        restored = sum(
            item.token_count if item.token_count is not None
            else count_tokens(item.content, self._model_name)
            for item in self._messages
        )
        self._latest_usage = TokenUsage(
            prompt_tokens=restored,
            total_tokens=restored,
        )

        return len(self._messages)

    def set_total_usage(self, usage: TokenUsage) -> None:
        self._total_usage = usage

    def answer_dangling_tool_calls(self) -> int:
        """Give every tool call a result, inventing one where it is missing.

        A turn cut short between the model asking for a tool and the tool
        answering leaves a call with no result, which providers reject on the
        next request. Filling the gap keeps an interrupted turn resumable.
        """

        answered = {
            item.tool_call_id
            for item in self._messages
            if item.role == 'tool' and item.tool_call_id
        }

        repaired: list[MessageItem] = []
        added = 0
        index = 0

        while index < len(self._messages):
            item = self._messages[index]
            repaired.append(item)
            index += 1

            if item.role != 'assistant' or not item.tool_calls:
                continue

            # Keep the results that did arrive where they are, and fill the
            # gaps in after them so the order still matches the call order.
            while index < len(self._messages) and self._messages[index].role == 'tool':
                repaired.append(self._messages[index])
                index += 1

            for tool_call in item.tool_calls:
                call_id = tool_call.get('id')
                if not call_id or call_id in answered:
                    continue

                repaired.append(
                    MessageItem(
                        role='tool',
                        content=INTERRUPTED_TOOL_OUTPUT,
                        tool_call_id=call_id,
                        token_count=count_tokens(INTERRUPTED_TOOL_OUTPUT, self._model_name),
                    )
                )
                answered.add(call_id)
                added += 1

        self._messages = repaired
        return added

    def get_messages(self) -> list[dict[str, Any]]:
        messages = []

        system_prompt = self._system_prompt
        if self._task_context:
            system_prompt = f"{system_prompt}\n\n{self._task_context}"
        if self._repo_map:
            system_prompt = f"{system_prompt}\n\n{self._repo_map}"
        if self._pinned_state:
            system_prompt = f"{system_prompt}\n\n{self._pinned_state}"
        if system_prompt:
            messages.append(
                {
                'role': 'system',
                'content': system_prompt
                }
            )
        
        for item in self._messages:
            messages.append(item.to_dict())
        
        return messages

    def set_task_context(self, context: str | None) -> None:
        self._task_context = context

    def set_repo_map(self, repo_map: str | None) -> None:
        self._repo_map = repo_map

    def build_repo_map(self, root: str | None = None, token_budget: int = 4000, **kwargs: Any) -> str:
        try:
            from context.repo_map import build_repo_map as _build
        except Exception:
            return ""
        target = root or getattr(self.config, "cwd", None)
        try:
            text = _build(target, token_budget=token_budget, **kwargs)
        except Exception:
            return ""
        self._repo_map = text or None
        return text
    
    def add_tool_result(
            self, 
            tool_call_id: str, 
            content: str
            ) -> None:
        max_output_tokens = min(
            self.config.max_tool_output_tokens,
            max(256, self.config.effective_context_window // 16),
        )
        token_count = count_tokens(content, self._model_name)
        if token_count > max_output_tokens:
            output_ref = self._save_tool_output(tool_call_id, content)
            suffix = f"\nTool output truncated for context. Full output saved at: {output_ref}"
            content = truncate_text(
                content, self._model_name, max_output_tokens,
                suffix=suffix, preserve_lines=True,
            )
            token_count = count_tokens(content, self._model_name)

        item = MessageItem(
            role='tool',
            content=content,
            tool_call_id=tool_call_id,
            token_count=token_count
        )

        self._messages.append(item)

    def set_latest_usage(self, usage: TokenUsage) -> None:
        self._latest_usage = usage

    def add_usage(self, usage: TokenUsage):
        self._total_usage += usage

    @property
    def total_usage(self) -> TokenUsage:
        return self._total_usage

    def needs_compression(self, tools: list[dict[str, Any]] | None = None) -> bool:
        estimate = estimate_request_tokens(
            self.get_messages(),
            tools,
            model=self._model_name,
            tokenizer_encoding=self.config.effective_tokenizer_encoding,
        )
        return estimate > (self.config.effective_context_window * 0.70)

    @staticmethod
    def _save_tool_output(tool_call_id: str, content: str) -> str:
        output_dir = get_data_dir() / "tool-outputs"
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / f"{uuid4().hex}.txt"
        path.write_text(content, encoding="utf-8")
        return str(path)

    def replace_with_summary(self, summary: str) -> None:

        self._messages = []

        continuation_content = f"""# Context Restoration (Previous Session Compacted)

        The previous conversation was compacted due to context length limits. Below is a detailed summary of the work done so far. 

        **CRITICAL: Actions listed under "COMPLETED ACTIONS" are already done. DO NOT repeat them.**

        ---

        {summary}

        ---

        Resume work from where we left off. Focus ONLY on the remaining tasks."""

        summary_item = MessageItem(
            role="user",
            content=continuation_content,
            token_count=count_tokens(continuation_content, self._model_name),
        )
        self._messages.append(summary_item)

        ack_content = """I've reviewed the context from the previous session. I understand:
- The original goal and what was requested
- Which actions are ALREADY COMPLETED (I will NOT repeat these)
- The current state of the project
- What still needs to be done

I'll continue with the REMAINING tasks only, starting from where we left off."""
        ack_item = MessageItem(
            role="assistant",
            content=ack_content,
            token_count=count_tokens(ack_content, self._model_name),
        )
        self._messages.append(ack_item)

        continue_content = (
            "Continue with the REMAINING work only. Do NOT repeat any completed actions. "
            "Proceed with the next step as described in the context above."
        )

        continue_item = MessageItem(
            role="user",
            content=continue_content,
            token_count=count_tokens(continue_content, self._model_name),
        )
        self._messages.append(continue_item)

    def rolling_compact(self, *, keep_recent_messages: int = 8) -> dict[str, int]:
        """Deterministic compaction for long histories.

        Keeps the user goal, the project fingerprint, the modified file list
        and the latest error output verbatim, and summarises older tool
        results so a small-context model stays accurate. No model call is made.
        """
        from agent.harness.session_state import modified_files

        stats = {"tool_results": 0, "assistant_messages": 0}
        if len(self._messages) <= keep_recent_messages:
            return stats

        goal_item = next(
            (item for item in self._messages if item.role == "user" and item.content.strip()),
            None,
        )
        goal = goal_item.content.strip()[:800] if goal_item else None

        latest_error: str | None = None
        for item in reversed(self._messages):
            if item.role != "tool" or not item.content:
                continue
            lower = item.content.lower()
            if "error" in lower or "failed" in lower or "traceback" in lower:
                latest_error = item.content.strip()[:600]
                break

        files = modified_files(getattr(self.config, "cwd", None))[:20]
        if goal or files or latest_error or self._project_environment:
            lines = ["<session_state>"]
            if goal:
                lines.append(f"user_goal: {goal}")
            if files:
                lines.append("modified_files: " + ", ".join(files))
            if latest_error:
                lines.append(f"latest_error: {latest_error}")
            if self._project_environment:
                lines.append(self._project_environment)
            lines.append("</session_state>")
            self._pinned_state = "\n".join(lines)

        cutoff = len(self._messages) - keep_recent_messages
        for index, item in enumerate(self._messages):
            if index >= cutoff:
                break
            if item is goal_item or item.pruned_at:
                continue
            if item.role == "tool":
                digest = self._summarize_verbose_tool_output(item.content)
                item.content = f"[Compacted old tool output] {digest}"
                item.pruned_at = datetime.now()
                item.token_count = count_tokens(item.content, self._model_name)
                stats["tool_results"] += 1
            elif item.role == "assistant" and len(item.content) > 600:
                item.content = item.content[:400].rstrip() + " ... [older reasoning compacted]"
                item.token_count = count_tokens(item.content, self._model_name)
                stats["assistant_messages"] += 1

        return stats

    def prune_tool_outputs(self) -> int:

        user_message_count = sum(1 for message in self._messages if message.role == 'user')

        if user_message_count < 2:
            return 0

        total_tokens = 0
        pruned_tokens = 0
        to_prune: list[MessageItem] = []

        for message in reversed(self._messages):
            if message.role == 'tool' and message.tool_call_id:

                if message.pruned_at:
                    break

                tokens = message.token_count or count_tokens(message.content, self._model_name)
                total_tokens += tokens

                if total_tokens > self.PRUNE_PROTECT_TOKENS:
                    pruned_tokens += tokens
                    to_prune.append(message)

        if pruned_tokens < self.PRUNE_MINIMUM_TOKENS:
            return 0

        pruned_count = 0
        reclaimed_tokens = 0

        for message in to_prune:
            before = message.token_count or 0
            reference_marker = "Full output saved at: "
            reference = (
                message.content.split(reference_marker, 1)[1].strip()
                if reference_marker in message.content
                else None
            )
            digest = self._summarize_verbose_tool_output(message.content)
            message.content = f"[Compacted old tool output] {digest}"
            if reference:
                message.content += f" Full output remains at: {reference}"
            message.token_count = count_tokens(message.content, self._model_name)
            message.pruned_at = datetime.now()
            reclaimed_tokens += before - message.token_count
            pruned_count += 1

        # The last reported usage still reflects the unpruned payload. Discount it
        # so needs_compression() doesn't compact away context that pruning just freed.
        self._latest_usage = TokenUsage(
            prompt_tokens=max(0, self._latest_usage.prompt_tokens - reclaimed_tokens),
            completion_tokens=self._latest_usage.completion_tokens,
            total_tokens=max(0, self._latest_usage.total_tokens - reclaimed_tokens),
            cached_tokens=self._latest_usage.cached_tokens,
        )

        return pruned_count

    @staticmethod
    def _summarize_verbose_tool_output(content: str) -> str:
        """Build a concise 1-line structured digest for compacted terminal/DOM output."""
        raw = content or ""
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        hints: list[str] = []
        for prefix in ("URL:", "Title:", "Delta:", "Exit code:", "Status:", "Command:"):
            match = next((ln for ln in lines if ln.startswith(prefix)), None)
            if match:
                hints.append(match[:100])
        err_line = next(
            (
                ln
                for ln in lines
                if any(tok in ln.lower() for tok in ("error", "failed", "exception", "traceback", "active modal"))
            ),
            None,
        )
        if err_line and err_line not in hints:
            hints.append(err_line[:110])
        if not hints and lines:
            hints.append(lines[0][:100])
            if len(lines) > 1 and lines[-1] != lines[0]:
                hints.append(f"... {lines[-1][:80]}")
        meta = f"({len(lines)} lines, {len(raw)} chars)"
        body = " | ".join(hints[:4]) if hints else "empty output"
        return f"{body} {meta}".strip()

