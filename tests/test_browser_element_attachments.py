from pathlib import Path

import pytest

from config.config import Config
from kryth.bridge.protocol import BridgeEvent
from kryth.bridge.service import KrythService, _parse_browser_element_attachments


def test_parse_browser_element_attachments_list_and_dict_shapes():
    element = {
        "type": "browser_element",
        "ref": "@e12",
        "selector": "button.submit",
        "tag": "button",
        "role": "button",
        "text": "Submit",
        "accessible_name": "Submit",
        "bounds": {"x": 1, "y": 2, "width": 3, "height": 4},
        "url": "https://example.com",
        "attributes": {"id": "go"},
    }
    from_list = _parse_browser_element_attachments([element])
    from_dict = _parse_browser_element_attachments({"browser_elements": [element]})
    assert len(from_list) == 1
    assert from_list == from_dict
    assert from_list[0]["ref"] == "@e12"
    assert from_list[0]["bounds"] == {"x": 1, "y": 2, "width": 3, "height": 4}


def test_parse_browser_element_attachments_drops_invalid_entries():
    assert _parse_browser_element_attachments(None) == []
    assert _parse_browser_element_attachments("bad") == []
    assert _parse_browser_element_attachments([{"tag": "button"}]) == []
    assert _parse_browser_element_attachments([{"selector": "div.card"}]) == []
    assert _parse_browser_element_attachments([{"selector": "div.card", "tag": "div"}])[0]["ref"] is None
    assert _parse_browser_element_attachments([{"type": "file_diff", "selector": "a", "tag": "a"}]) == []


@pytest.mark.asyncio
async def test_submit_prompt_injects_selected_browser_elements_into_agent_context(tmp_path: Path):
    events: list[BridgeEvent] = []

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    svc = KrythService(Config(cwd=tmp_path), emit=emit)
    captured: dict[str, str] = {}

    async def fake_execute(message: str, images=None) -> None:  # noqa: ANN001
        captured["message"] = message

    svc._agent = object()  # type: ignore[assignment]
    svc._execute_turn = fake_execute  # type: ignore[method-assign]

    payload = {
        "message": "Improve this section",
        "attachments": [
            {
                "type": "browser_element",
                "ref": "@e12",
                "selector": "button.submit",
                "tag": "button",
                "role": "button",
                "text": "Submit",
                "bounds": {"x": 10, "y": 20, "width": 80, "height": 30},
                "url": "https://example.com",
                "attributes": {"id": "submit"},
            },
            {
                "type": "browser_element",
                "ref": "@e18",
                "selector": "div.card",
                "tag": "div",
                "role": "region",
                "text": "Card body",
                "bounds": {"x": 0, "y": 0, "width": 200, "height": 120},
                "url": "https://example.com",
            },
        ],
    }
    await svc._handle_submit_prompt(payload, "req-1")
    assert svc._turn_task is not None
    await svc._turn_task

    message = captured["message"]
    assert message.startswith("Improve this section")
    assert "<browser_element_context>" in message
    assert '"@e12"' in message and "button.submit" in message
    assert '"@e18"' in message and "div.card" in message
    assert len(svc._last_browser_elements) == 2
