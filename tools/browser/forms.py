"""Form handling helpers for KRYTH Browser (Phase 6)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class FormField:
    ref: str
    tag: str = ""
    field_type: str | None = None
    label: str = ""
    required: bool = False
    disabled: bool = False
    readonly: bool = False
    value: Any = None
    options: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def validate_field_value(field: FormField, value: Any) -> tuple[bool, str | None]:
    """Validate a value against a form field's constraints."""
    if field.disabled or field.readonly:
        return False, "Field is disabled or read-only."
    if field.required and (value is None or str(value).strip() == ""):
        return False, "Required field is empty."
    if field.field_type == "select" and field.options:
        if str(value) not in field.options:
            return False, f"Value {value!r} is not a valid option."
    if field.field_type in ("checkbox", "radio"):
        if value not in (True, False, "true", "false", "on", "off", None):
            return False, "Invalid boolean value."
    return True, None


def detect_validation_errors(fields: list[FormField]) -> list[str]:
    errors: list[str] = []
    for f in fields:
        if f.error:
            errors.append(f"{f.ref}: {f.error}")
        if f.required and (f.value is None or str(f.value).strip() == ""):
            errors.append(f"{f.ref}: required field missing")
    return errors


def extract_fields_from_observation(observation: dict[str, Any]) -> list[FormField]:
    """Best-effort extraction of form fields from an observation dict."""
    out: list[FormField] = []
    elems = observation.get("elements") if isinstance(observation, dict) else None
    if not isinstance(elems, list):
        return out
    for e in elems:
        if not isinstance(e, dict):
            continue
        tag = str(e.get("tag") or "").lower()
        if tag not in ("input", "textarea", "select"):
            continue
        ftype = e.get("type") or e.get("type_attr")
        out.append(FormField(
            ref=str(e.get("ref") or e.get("id") or ""),
            tag=tag,
            field_type=str(ftype).lower() if ftype else None,
            label=str(e.get("label") or e.get("name") or ""),
            required=bool(e.get("required", False)),
            disabled=bool(e.get("disabled", False)),
            readonly=bool(e.get("readonly", False)),
            value=e.get("value"),
            options=list(e.get("options") or []),
        ))
    return out


__all__ = [
    "FormField",
    "validate_field_value",
    "detect_validation_errors",
    "extract_fields_from_observation",
]
