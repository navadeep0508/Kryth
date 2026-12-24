"""Tests for KRYTH identity and self-awareness in the system prompt."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from prompts.identity import get_identity_section
from prompts.system import get_system_prompt


def test_identity_section_includes_kryth_and_creator() -> None:
    text = get_identity_section()
    assert "KRYTH" in text
    assert "Navadeep Pullagura" in text
    assert "navadeep0508" in text
    assert "KRYTH Desktop" in text


def test_identity_section_includes_safe_runtime_context_without_secrets() -> None:
    cfg = SimpleNamespace(
        model_name="nvidia/nemotron-3.5-super-vl-120b-a12b",
        model=SimpleNamespace(provider="nvidia", api_key="secret-should-not-appear"),
        execution_mode="agent",
        approval="ask",
        cwd=Path("."),
        user_instructions=None,
        developer_instructions=None,
    )
    text = get_identity_section(cfg)
    assert "nvidia/nemotron-3.5-super-vl-120b-a12b (nvidia)" in text
    assert "Execution Mode" in text
    assert "Approval Policy" in text
    assert "secret-should-not-appear" not in text

    full_prompt = get_system_prompt(cfg)
    assert "KRYTH" in full_prompt
    assert "Navadeep Pullagura" in full_prompt
    assert "secret-should-not-appear" not in full_prompt
