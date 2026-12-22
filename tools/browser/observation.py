"""Structured browser observation for Phase 4 perception.

This module turns the raw result returned by the Rust/WebView2 browser
bridge into a bounded, validated, structured observation that the planner
and executor can consume. It does not execute browser actions and does not
bypass the permission manager.

Design notes:
- An observation is a snapshot in time. Element references (``@eN``) are
  only valid within the observation that produced them.
- Observations are bounded: visible text and element lists are truncated
  to keep planner prompts small.
- Source is recorded explicitly so callers can tell whether data came from
  DOM, accessibility, or a screenshot.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

# Hard caps to keep observations bounded and laptop-friendly.
MAX_TEXT_CHARS = 4000
MAX_ELEMENTS = 200
MAX_ELEMENT_LABEL_CHARS = 120
MAX_HEADINGS = 40
MAX_LANDMARKS = 40

OBSERVATION_SOURCES = frozenset({"dom", "accessibility", "screenshot", "mixed"})


@dataclass
class ObservedElement:
    """A single grounded, actionable element from one observation."""

    ref: str  # e.g. "@e3"
    tag: str = ""
    role: str | None = None
    label: str = ""
    placeholder: str | None = None
    value: str | None = None
    name: str | None = None
    element_id: str | None = None
    href: str | None = None
    disabled: bool = False
    readonly: bool = False
    checked: bool | None = None
    visible: bool = True
    enabled: bool = True
    in_viewport: bool = False
    in_modal: bool = False
    in_iframe: bool = False
    in_shadow: bool = False
    frame_context: str | None = None
    type_attr: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BrowserObservation:
    """A bounded, structured observation of a browser page."""

    observation_id: str
    timestamp: float
    source: str = "dom"  # dom | accessibility | screenshot | mixed
    url: str | None = None
    title: str | None = None
    ready_state: str | None = None
    loading: bool = False
    text: str = ""
    elements: list[ObservedElement] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)
    landmarks: list[str] = field(default_factory=list)
    active_modal: str | None = None
    scroll_position: float | None = None
    viewport_width: int | None = None
    viewport_height: int | None = None
    inaccessible_frames: int = 0
    console_errors: list[str] = field(default_factory=list)
    stale: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["elements"] = [e.to_dict() if isinstance(e, ObservedElement) else e for e in self.elements]
        return d

    def element_refs(self) -> set[str]:
        return {e.ref for e in self.elements}

    def get_element(self, ref: str) -> ObservedElement | None:
        ref = ref.strip()
        if not ref.startswith("@"):
            ref = "@" + ref
        for e in self.elements:
            if e.ref == ref:
                return e
        return None

    def is_stale_ref(self, ref: str) -> bool:
        """A ref is stale if it is not present in this observation."""
        return self.get_element(ref) is None


def _truncate(s: Any, limit: int) -> str:
    if s is None:
        return ""
    text = str(s)
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _normalize_ref(raw: Any) -> str | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if not s.startswith("@"):
        s = "@" + s
    return s


def _is_sensitive_element(item: dict[str, Any]) -> bool:
    """Return True if an element likely carries a secret value."""
    if not isinstance(item, dict):
        return False
    t = str(item.get("type") or item.get("type_attr") or "").lower()
    if t in {"password", "hidden"} and t == "password":
        return True
    haystack = " ".join(
        str(item.get(k) or "") for k in ("name", "id", "element_id", "label", "placeholder", "autocomplete", "ref")
    ).lower()
    sensitive_tokens = ("password", "passwd", "otp", "passcode", "token", "secret",
                        "api_key", "apikey", "cvv", "cvc", "card", "pin")
    if any(tok in haystack for tok in sensitive_tokens):
        # Only treat as sensitive when it is an input-like element or has a value.
        tag = str(item.get("tag") or item.get("tagName") or "").lower()
        if tag in ("", "input", "textarea") or item.get("value") is not None:
            return True
    if t in {"password"}:
        return True
    return False


def _parse_elements_from_list(raw: Any) -> list[ObservedElement]:
    out: list[ObservedElement] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        ref = _normalize_ref(item.get("ref") or item.get("id") or item.get("selector"))
        if not ref:
            continue
        # Redact sensitive input values (passwords, OTPs, tokens) so they never
        # enter observations, LLM context, or checkpoints.
        raw_value = item.get("value")
        if _is_sensitive_element(item):
            raw_value = None
        el = ObservedElement(
            ref=ref,
            tag=str(item.get("tag") or item.get("tagName") or "").lower(),
            role=item.get("role"),
            label=_truncate(item.get("label") or item.get("name") or item.get("text") or "", MAX_ELEMENT_LABEL_CHARS),
            placeholder=item.get("placeholder"),
            value=raw_value,
            name=item.get("name"),
            element_id=item.get("id") if item.get("id") and not str(item.get("id")).startswith("@") else item.get("element_id"),
            href=item.get("href"),
            disabled=bool(item.get("disabled", False)),
            readonly=bool(item.get("readonly", False)),
            checked=item.get("checked"),
            visible=bool(item.get("visible", True)),
            enabled=bool(item.get("enabled", True)) if item.get("enabled") is not None else not bool(item.get("disabled", False)),
            in_viewport=bool(item.get("in_viewport", item.get("viewport", False))),
            in_modal=bool(item.get("in_modal", item.get("modal", False))),
            in_iframe=bool(item.get("in_iframe", item.get("iframe", False))),
            in_shadow=bool(item.get("in_shadow", item.get("shadow", False))),
            frame_context=item.get("frame_context") or item.get("frame"),
            type_attr=item.get("type") or item.get("type_attr"),
        )
        out.append(el)
        if len(out) >= MAX_ELEMENTS:
            break
    return out


def _parse_elements_from_snapshot_text(snapshot: str) -> list[ObservedElement]:
    """Parse @eN lines produced by the Rust JS snapshot into ObservedElements."""
    out: list[ObservedElement] = []
    if not isinstance(snapshot, str):
        return out
    for line in snapshot.splitlines():
        line = line.strip()
        # Expected shape: @e3 button[role=button]#id [viewport, disabled]: "label"
        if not line.startswith("@"):
            continue
        # ref
        parts = line.split(" ", 2)
        if len(parts) < 2:
            continue
        ref = parts[0].strip()
        if not ref.startswith("@"):
            continue
        # tag + ctx in brackets
        rest = parts[1] if len(parts) == 2 else " ".join(parts[1:])
        # extract bracketed context
        ctx: list[str] = []
        label = ""
        # label is in quotes
        if '"' in rest:
            idx = rest.find('"')
            label = rest[idx + 1:]
            if label.endswith('"'):
                label = label[:-1]
            rest = rest[:idx].rstrip()
        # bracketed tags
        bracket_start = rest.find("[")
        bracket_end = rest.rfind("]")
        if bracket_start != -1 and bracket_end != -1 and bracket_end > bracket_start:
            ctx = [c.strip() for c in rest[bracket_start + 1:bracket_end].split(",") if c.strip()]
            rest = rest[:bracket_start].rstrip()
        # tag is first token of rest
        tag_token = rest.split()[0] if rest.split() else ""
        tag = tag_token.lower()
        # strip role/type suffixes for tag (keep in tag token for now)
        # disabled/checked from ctx
        disabled = "disabled" in ctx
        checked = True if "checked" in ctx else None
        in_modal = "modal" in ctx
        in_viewport = "viewport" in ctx
        in_iframe = "iframe" in ctx
        in_shadow = "shadow" in ctx
        el = ObservedElement(
            ref=ref,
            tag=tag,
            label=_truncate(label, MAX_ELEMENT_LABEL_CHARS),
            disabled=disabled,
            checked=checked,
            visible=True,
            enabled=not disabled,
            in_viewport=in_viewport,
            in_modal=in_modal,
            in_iframe=in_iframe,
            in_shadow=in_shadow,
        )
        out.append(el)
        if len(out) >= MAX_ELEMENTS:
            break
    return out


def parse_observation(raw: Any, *, source: str = "dom", observation_id: str | None = None) -> BrowserObservation:
    """Parse a raw bridge/executor result into a bounded BrowserObservation.

    ``raw`` may be a dict (browser_result), a string snapshot, or None.
    """
    if source not in OBSERVATION_SOURCES:
        source = "dom"
    obs_id = observation_id or f"obs-{uuid.uuid4().hex[:12]}"
    ts = time.time()

    url = None
    title = None
    text = ""
    snapshot_text = None
    active_modal = None
    scroll_position = None
    console_errors: list[str] = []
    inaccessible_frames = 0
    loading = False
    ready_state = None
    viewport_width = None
    viewport_height = None
    elements: list[ObservedElement] = []
    headings: list[str] = []
    landmarks: list[str] = []

    if isinstance(raw, dict):
        # Could be a browser_result dict or an already-structured observation.
        if "observation_id" in raw and "elements" in raw and isinstance(raw.get("elements"), list):
            # Already structured: validate + bound.
            url = raw.get("url")
            title = raw.get("title")
            text = _truncate(raw.get("text") or "", MAX_TEXT_CHARS)
            active_modal = raw.get("active_modal")
            scroll_position = raw.get("scroll_position")
            console_errors = list(raw.get("console_errors") or [])
            loading = bool(raw.get("loading", False))
            ready_state = raw.get("ready_state")
            viewport_width = raw.get("viewport_width")
            viewport_height = raw.get("viewport_height")
            headings = [str(h) for h in (raw.get("headings") or [])][:MAX_HEADINGS]
            landmarks = [str(l) for l in (raw.get("landmarks") or [])][:MAX_LANDMARKS]
            inaccessible_frames = raw.get("inaccessible_frames", 0) or 0
            elements = _parse_elements_from_list(raw.get("elements"))[:MAX_ELEMENTS]
            src = raw.get("source")
            if src in OBSERVATION_SOURCES:
                source = src
            oid = raw.get("observation_id")
            if isinstance(oid, str) and oid:
                obs_id = oid
            ts_raw = raw.get("timestamp")
            if isinstance(ts_raw, (int, float)):
                ts = float(ts_raw)
        else:
            url = raw.get("url")
            title = raw.get("title")
            text = _truncate(raw.get("text") or "", MAX_TEXT_CHARS)
            snapshot_text = raw.get("snapshot")
            active_modal = raw.get("active_modal")
            scroll_position = raw.get("scroll_position")
            console_errors = list(raw.get("console_errors") or [])
            loading = bool(raw.get("loading", False))
            ready_state = raw.get("ready_state")
            viewport_width = raw.get("viewport_width")
            viewport_height = raw.get("viewport_height")
            headings = [str(h) for h in (raw.get("headings") or [])][:MAX_HEADINGS]
            landmarks = [str(l) for l in (raw.get("landmarks") or [])][:MAX_LANDMARKS]
            inaccessible_frames = raw.get("inaccessible_frames", 0) or 0
            # elements may be provided directly
            if isinstance(raw.get("elements"), list):
                elements = _parse_elements_from_list(raw.get("elements"))[:MAX_ELEMENTS]
            elif isinstance(snapshot_text, str):
                elements = _parse_elements_from_snapshot_text(snapshot_text)[:MAX_ELEMENTS]
            # nested browser_result
            br = raw.get("browser_result")
            if (not elements) and isinstance(br, dict):
                nested = parse_observation(br, source=source, observation_id=obs_id)
                # merge without overwriting top-level url/title if present
                if url is None:
                    url = nested.url
                if title is None:
                    title = nested.title
                if not text:
                    text = nested.text
                if not elements:
                    elements = nested.elements
                if active_modal is None:
                    active_modal = nested.active_modal
                if scroll_position is None:
                    scroll_position = nested.scroll_position
                if not console_errors:
                    console_errors = nested.console_errors
    elif isinstance(raw, str):
        # Treat as snapshot text
        snapshot_text = raw
        elements = _parse_elements_from_snapshot_text(raw)[:MAX_ELEMENTS]
        # try to extract url/title? not available
    # fallback: parse snapshot text if no elements yet
    if not elements and isinstance(snapshot_text, str):
        elements = _parse_elements_from_snapshot_text(snapshot_text)[:MAX_ELEMENTS]

    # bound text
    text = _truncate(text, MAX_TEXT_CHARS)

    return BrowserObservation(
        observation_id=obs_id,
        timestamp=ts,
        source=source,
        url=url,
        title=title,
        ready_state=ready_state,
        loading=loading,
        text=text,
        elements=elements,
        headings=headings,
        landmarks=landmarks,
        active_modal=active_modal,
        scroll_position=scroll_position,
        viewport_width=viewport_width,
        viewport_height=viewport_height,
        inaccessible_frames=inaccessible_frames,
        console_errors=console_errors[:10],
    )


def observation_size(obs: BrowserObservation) -> int:
    """Approximate serialized size in characters (for budgeting)."""
    return len(obs.to_dict().__repr__())


def refs_in_observation(obs: BrowserObservation) -> set[str]:
    return obs.element_refs()


def validate_ref(ref: str, obs: BrowserObservation) -> bool:
    return obs.get_element(ref) is not None


def reject_stale_refs(refs: Iterable[str], obs: BrowserObservation) -> list[str]:
    """Return the subset of refs not present in obs (stale/unknown)."""
    return [r for r in refs if obs.get_element(r) is None]
