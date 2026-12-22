from __future__ import annotations

from tools.browser.observation import (
    BrowserObservation,
    parse_observation,
    reject_stale_refs,
    validate_ref,
)


def test_parse_from_browser_result_dict():
    raw = {
        "url": "https://example.com",
        "title": "Example",
        "text": "hello world",
        "snapshot": "@e1 button#submit [viewport]: \"Submit\"\n@e2 input#q [viewport]: \"query\"",
        "active_modal": None,
        "scroll_position": 12.5,
        "console_errors": ["[console.error] boom"],
    }
    obs = parse_observation(raw, source="dom")
    assert obs.url == "https://example.com"
    assert obs.title == "Example"
    assert "hello" in obs.text
    assert len(obs.elements) == 2
    assert obs.elements[0].ref == "@e1"
    assert obs.elements[1].ref == "@e2"
    assert obs.scroll_position == 12.5
    assert obs.console_errors == ["[console.error] boom"]
    assert obs.source == "dom"


def test_observation_id_and_timestamp():
    obs = parse_observation({"url": "https://x.com"}, observation_id="obs-123")
    assert obs.observation_id == "obs-123"
    assert isinstance(obs.timestamp, float)


def test_size_limits_text():
    raw = {"text": "a" * 10000}
    obs = parse_observation(raw)
    assert len(obs.text) <= 4000


def test_size_limits_elements():
    elems = [{"ref": f"@e{i}", "label": "x"} for i in range(500)]
    raw = {"elements": elems}
    obs = parse_observation(raw)
    assert len(obs.elements) <= 200


def test_stale_ref_detection():
    raw = {"snapshot": "@e1 button [viewport]: \"Go\""}
    obs = parse_observation(raw)
    assert validate_ref("@e1", obs) is True
    assert validate_ref("e1", obs) is True
    assert validate_ref("@e999", obs) is False
    assert reject_stale_refs(["@e1", "@e999"], obs) == ["@e999"]


def test_parse_from_snapshot_string():
    snap = "@e1 a [viewport]: \"Home\"\n@e2 input#q [disabled]: \"q\""
    obs = parse_observation(snap)
    assert len(obs.elements) == 2
    assert obs.elements[1].disabled is True


def test_parse_already_structured():
    raw = {
        "observation_id": "o1",
        "timestamp": 123.0,
        "source": "accessibility",
        "url": "https://y.com",
        "elements": [{"ref": "@e5", "tag": "button", "label": "OK", "disabled": False}],
        "headings": ["H1"],
        "landmarks": ["main"],
        "viewport_width": 1280,
        "viewport_height": 720,
    }
    obs = parse_observation(raw)
    assert obs.observation_id == "o1"
    assert obs.timestamp == 123.0
    assert obs.source == "accessibility"
    assert obs.elements[0].ref == "@e5"
    assert obs.headings == ["H1"]
    assert obs.landmarks == ["main"]
    assert obs.viewport_width == 1280


def test_element_refs_set():
    raw = {"snapshot": "@e1 button [viewport]: \"A\"\n@e2 link [viewport]: \"B\""}
    obs = parse_observation(raw)
    assert obs.element_refs() == {"@e1", "@e2"}


def test_to_dict_roundtrip():
    raw = {"url": "https://z.com", "snapshot": "@e1 button [viewport]: \"Go\""}
    obs = parse_observation(raw)
    d = obs.to_dict()
    assert d["url"] == "https://z.com"
    assert isinstance(d["elements"], list)
    assert d["elements"][0]["ref"] == "@e1"


def test_invalid_source_falls_back():
    obs = parse_observation({"url": "https://x.com"}, source="bogus")
    assert obs.source == "dom"
