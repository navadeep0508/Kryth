import json
import math
from dataclasses import dataclass
from typing import Any

def get_tokenizer(model: str):
    try:
        import tiktoken
    except Exception:
        return None
    try:
        return tiktoken.encoding_for_model(model)
    except Exception:
        pass
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None

def count_tokens(text: str, model: str = "") -> int:
    tokenizer = get_tokenizer(model)

    if tokenizer:
        return len(tokenizer.encode(text))

    return estimate_tokens(text)

def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4) # on avg 1 token is ~ 4 characters


@dataclass(frozen=True)
class RequestSizeEstimate:
    estimated_tokens: int
    serialized_bytes: int
    estimator: str


_IMAGE_TOKEN_ALLOWANCE = 1024


def _strip_data_urls_for_estimate(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Replace base64 data URLs in message content with a compact placeholder.

    Returns ``(sanitized_payload, image_count)`` so token estimation does not
    count hundreds of kilobytes of base64 image bytes as text tokens.
    """
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return payload, 0

    image_count = 0
    sanitized_messages: list[Any] = []
    changed = False

    for msg in messages:
        if not isinstance(msg, dict) or not isinstance(msg.get("content"), list):
            sanitized_messages.append(msg)
            continue

        new_parts: list[Any] = []
        part_changed = False
        for part in msg["content"]:
            if isinstance(part, dict) and part.get("type") == "image_url":
                img_obj = part.get("image_url")
                url = img_obj.get("url") if isinstance(img_obj, dict) else None
                if isinstance(url, str) and url.startswith("data:") and ";base64," in url:
                    image_count += 1
                    part_changed = True
                    new_parts.append(
                        {
                            **part,
                            "image_url": {
                                **img_obj,
                                "url": "data:image/png;base64,<image>",
                            },
                        }
                    )
                    continue
            new_parts.append(part)

        if part_changed:
            changed = True
            sanitized_messages.append({**msg, "content": new_parts})
        else:
            sanitized_messages.append(msg)

    if not changed:
        return payload, 0

    return {**payload, "messages": sanitized_messages}, image_count


def estimate_serialized_request(
    payload: dict[str, Any],
    *,
    model: str = "",
    tokenizer_encoding: str | None = None,
) -> RequestSizeEstimate:
    """Estimate the complete API body, using a known tokenizer or a byte bound."""
    sanitized_payload, image_count = _strip_data_urls_for_estimate(payload)
    serialized = json.dumps(sanitized_payload, ensure_ascii=False, separators=(",", ":"), default=str)
    serialized_bytes = len(serialized.encode("utf-8"))
    try:
        import tiktoken
        if tokenizer_encoding:
            tokenizer = tiktoken.get_encoding(tokenizer_encoding)
            estimator = f"tiktoken:{tokenizer_encoding}"
        elif model:
            tokenizer = tiktoken.encoding_for_model(model)
            estimator = f"tiktoken:model:{model}"
        else:
            tokenizer = None
            estimator = "utf8-byte-upper-bound"
    except Exception:
        tokenizer = None
        estimator = "utf8-byte-upper-bound"

    messages = sanitized_payload.get("messages", [])
    tools = sanitized_payload.get("tools", [])
    image_tokens = image_count * _IMAGE_TOKEN_ALLOWANCE
    if tokenizer is None:
        estimated = serialized_bytes + len(messages) * 8 + len(tools) * 16 + image_tokens + 64
    else:
        token_count = len(tokenizer.encode(serialized))
        framing = len(messages) * 8 + len(tools) * 16 + image_tokens + 64
        estimated = math.ceil(token_count * 1.10) + framing
    return RequestSizeEstimate(estimated, serialized_bytes, estimator)


def estimate_request_tokens(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    model: str = "",
    tokenizer_encoding: str | None = None,
) -> int:
    payload: dict[str, Any] = {"messages": messages}
    if tools:
        payload["tools"] = tools
    return estimate_serialized_request(
        payload, model=model, tokenizer_encoding=tokenizer_encoding
    ).estimated_tokens

def truncate_text(
        text: str, 
        model: str, 
        max_tokens: int, 
        suffix: str = "\n...[truncated]",
        preserve_lines: bool = True,
    ):

    current_tokens = count_tokens(text, model)

    if current_tokens <= max_tokens:
        return text
    
    suffix_tokens = count_tokens(suffix, model)
    target_tokens = max_tokens - suffix_tokens

    if target_tokens <= 0:
        return suffix.strip()

    if preserve_lines:
        return _truncate_by_lines(text, target_tokens, suffix, model)
    else:
        return _truncate_by_chars(text, target_tokens, suffix, model)

def _truncate_by_lines(text: str, target_tokens: int, suffix: str, model: str) -> str:
    lines = text.split("\n")
    result_lines: list[str] = []
    current_tokens = 0

    for line in lines:
        line_tokens = count_tokens(line + "\n", model)
        if current_tokens + line_tokens > target_tokens:
            break
        result_lines.append(line)
        current_tokens += line_tokens

    if not result_lines:
        # Fall back to character truncation if no complete lines fit
        return _truncate_by_chars(text, target_tokens, suffix, model)

    return "\n".join(result_lines) + suffix


def _truncate_by_chars(text: str, target_tokens: int, suffix: str, model: str) -> str:
    # Binary search for the right length
    low, high = 0, len(text)

    while low < high:
        mid = (low + high + 1) // 2
        if count_tokens(text[:mid], model) <= target_tokens:
            low = mid
        else:
            high = mid - 1

    return text[:low] + suffix
