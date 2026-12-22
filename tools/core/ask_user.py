"""Native interactive questioning tool (`ask_user`) for mid-loop clarification."""

from __future__ import annotations

import json
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field

from config.config import Config
from tools.base import Tool, ToolInvocation, ToolKind, ToolResult


UserInputRequester = Callable[..., Awaitable[dict[str, Any]]]


class AskUserParams(BaseModel):
    question: str = Field(
        ...,
        min_length=1,
        description="Clear, concise question to ask the user.",
    )
    options: list[str] = Field(
        default_factory=list,
        description="Optional clickable choices (prefer 2-4 concrete options when applicable).",
    )
    multi_select: bool = Field(
        False,
        description="Set true to allow selecting multiple options from the choices list.",
    )
    input_type: Literal["text", "secret", "confirm"] = Field(
        "text",
        description="Prompt style: 'text' for general input, 'secret' for masked credentials/tokens, 'confirm' for yes/no confirmations.",
    )
    allow_custom: bool = Field(
        True,
        description="Allow the user to enter a custom answer alongside or instead of options.",
    )


class AskUserTool(Tool):
    """Pause the current agent turn to ask the user for clarification or input."""

    name = "ask_user"
    description = (
        "MANDATORY UI question tool: invoke ask_user(question, options) instead of text questions. "
        "Whenever asking the user ANY question, requesting input, clarifying intent, or offering choices "
        "(including when asked to ask questions), pass 2-4 concrete clickable choices in `options` "
        "(or `input_type='secret'` for sensitive credentials) and wait for the returned tool result before continuing."
    )
    kind = ToolKind.READ
    read_only = True
    schema = AskUserParams

    def __init__(self, config: Config) -> None:
        super().__init__(config)
        self._requester: UserInputRequester | None = None

    def set_requester(self, requester: UserInputRequester | None) -> None:
        """Bind the active session's async user-input suspension callback."""
        self._requester = requester

    def is_mutating(self, params: dict[str, Any]) -> bool:
        return False

    def affected_paths(self, invocation: ToolInvocation) -> list[Any]:
        return []

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = AskUserParams(**invocation.params)
        if self._requester is None:
            return ToolResult.error_result(
                "Interactive ask_user requester is not attached to this session.",
                metadata={"tool_name": self.name, "error_retryable": False},
            )

        clean_options = [str(opt).strip() for opt in params.options if str(opt).strip()]
        if params.input_type == "confirm" and not clean_options:
            clean_options = ["Yes", "No"]

        response = await self._requester(
            question=params.question.strip(),
            options=clean_options,
            multi_select=params.multi_select,
            input_type=params.input_type,
            allow_custom=params.allow_custom,
            source=self.name,
            call_id=invocation.call_id,
        )

        skipped = bool(response.get("skipped"))
        if skipped:
            return ToolResult.success_result(
                output=(
                    "User skipped this question ('Let KRYTH decide'). "
                    "Choose the safest, most idiomatic default grounded in the repository and continue."
                ),
                metadata={
                    "tool_name": self.name,
                    "skipped": True,
                    "input_type": params.input_type,
                    "is_secret": params.input_type == "secret",
                },
            )

        raw_answer = response.get("answer")
        if isinstance(raw_answer, list):
            formatted = ", ".join(str(item) for item in raw_answer if str(item).strip())
            answer_payload: Any = [str(item) for item in raw_answer]
        elif isinstance(raw_answer, dict):
            formatted = json.dumps(raw_answer, ensure_ascii=False)
            answer_payload = raw_answer
        else:
            formatted = "" if raw_answer is None else str(raw_answer)
            answer_payload = formatted

        if params.input_type == "secret":
            return ToolResult.success_result(
                output=(
                    f"User provided secret input: {formatted}\n\n"
                    "SECURITY REQUIREMENT: Use this secret only where required and NEVER echo, repeat, "
                    "log, or include the raw secret value in chat responses, summaries, or markdown output."
                ),
                metadata={
                    "tool_name": self.name,
                    "skipped": False,
                    "input_type": "secret",
                    "is_secret": True,
                },
            )

        return ToolResult.success_result(
            output=f"User answered: {formatted}",
            metadata={
                "tool_name": self.name,
                "skipped": False,
                "input_type": params.input_type,
                "is_secret": False,
                "answer": answer_payload,
            },
        )
