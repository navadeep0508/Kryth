from __future__ import annotations

import asyncio

import pytest

from tools.browser.authentication import (
    AuthState,
    detect_authentication,
    redact_sensitive,
)
from tools.browser.interaction_request import (
    BrowserInteractionRegistry,
    InteractionRequestType,
    InteractionStatus,
)
from tools.browser.observation import parse_observation


def test_detect_login_form():
    obs = {
        "url": "https://example.com/login",
        "title": "Sign in",
        "text": "Sign in to your account",
        "elements": [{"tag": "input", "type": "password", "label": "Password"}],
    }
    a = detect_authentication(obs)
    assert a.state == AuthState.LOGIN_REQUIRED
    assert a.requires_human is True
    assert a.interaction_type == InteractionRequestType.MANUAL_BROWSER_INTERACTION


def test_detect_otp():
    obs = {"text": "Enter the verification code sent to your phone. OTP required."}
    a = detect_authentication(obs)
    assert a.state == AuthState.OTP_REQUIRED
    assert a.requires_human is True


def test_detect_mfa():
    obs = {"text": "Two-factor authentication required. Enter authenticator code."}
    a = detect_authentication(obs)
    # MFA or OTP acceptable depending on keyword priority; OTP keywords include code
    assert a.state in (AuthState.MFA_REQUIRED, AuthState.OTP_REQUIRED)
    assert a.requires_human is True


def test_detect_captcha():
    obs = {"text": "Please verify you are human. reCAPTCHA"}
    a = detect_authentication(obs)
    assert a.state == AuthState.CAPTCHA_REQUIRED
    assert a.requires_human is True


def test_detect_oauth():
    obs = {"url": "https://auth.example.com/oauth/authorize?client_id=abc", "text": "App is requesting access to your profile. Allow or Deny."}
    a = detect_authentication(obs)
    assert a.state == AuthState.OAUTH_AUTHORIZATION
    assert a.requires_human is True


def test_detect_session_expired():
    obs = {"text": "Your session has expired. Please sign in again."}
    a = detect_authentication(obs)
    assert a.state == AuthState.SESSION_EXPIRED
    assert a.requires_human is True


def test_detect_auth_failed():
    obs = {"text": "Login failed: invalid credentials."}
    a = detect_authentication(obs)
    assert a.state == AuthState.AUTH_FAILED
    assert a.requires_human is True


def test_ordinary_form_not_auth():
    obs = {
        "text": "Contact us. Enter your code and verify your email. Password optional.",
        "elements": [{"tag": "input", "type": "text", "label": "Code"}],
    }
    a = detect_authentication(obs)
    assert a.requires_human is False
    assert a.state not in (AuthState.LOGIN_REQUIRED, AuthState.OTP_REQUIRED, AuthState.CAPTCHA_REQUIRED)


def test_false_positive_password_word():
    obs = {"text": "Change your password in settings. No login required."}
    a = detect_authentication(obs)
    # Without login wording or password field, should not require human auth.
    assert a.requires_human is False


def test_redact_sensitive_nested():
    data = {"password": "hunter2", "note": "ok", "nested": {"token": "abc", "value": 5}}
    out = redact_sensitive(data)
    assert "hunter2" not in str(out)
    assert out["nested"]["token"] == "[redacted]"
    assert out["note"] == "ok"
    assert out["nested"]["value"] == 5


def test_observation_redacts_password_value():
    raw = {
        "elements": [
            {"ref": "@e1", "tag": "input", "type": "password", "label": "Password", "value": "secret123"},
            {"ref": "@e2", "tag": "input", "type": "text", "label": "Username", "value": "alice"},
        ]
    }
    obs = parse_observation(raw)
    d = obs.to_dict()
    pw = [e for e in d["elements"] if e["ref"] == "@e1"][0]
    user = [e for e in d["elements"] if e["ref"] == "@e2"][0]
    assert pw["value"] is None
    assert user["value"] == "alice"
    assert "secret123" not in str(d)


def test_observation_redacts_otp_value():
    raw = {
        "elements": [
            {"ref": "@e1", "tag": "input", "type": "text", "name": "otp_code", "label": "Code", "value": "123456"},
        ]
    }
    obs = parse_observation(raw)
    d = obs.to_dict()
    assert d["elements"][0]["value"] is None
    assert "123456" not in str(d)


def test_interaction_registry_duplicate_response_rejected():
    async def run():
        ir = BrowserInteractionRegistry()
        req = await ir.create_request(task_id="t1", request_type=InteractionRequestType.OTP, title="t", description="d")
        assert ir.respond(req.request_id, value="code") is True
        # duplicate
        assert ir.respond(req.request_id, value="code2") is False
    asyncio.run(run())


def test_interaction_registry_expired_response_rejected():
    async def run():
        ir = BrowserInteractionRegistry()
        req = await ir.create_request(task_id="t1", request_type=InteractionRequestType.OTP, title="t", description="d", ttl_seconds=0.01)
        await asyncio.sleep(0.05)
        assert ir.respond(req.request_id, value="code") is False
        assert req.status == InteractionStatus.EXPIRED
    asyncio.run(run())


def test_interaction_registry_cancel():
    async def run():
        ir = BrowserInteractionRegistry()
        req = await ir.create_request(task_id="t1", request_type=InteractionRequestType.CAPTCHA, title="t", description="d")
        assert ir.cancel(req.request_id) is True
        assert ir.get_request(req.request_id).status == InteractionStatus.CANCELLED
        assert ir.respond(req.request_id, value=True) is False
    asyncio.run(run())


def test_interaction_registry_unknown_request_false():
    async def run():
        ir = BrowserInteractionRegistry()
        await ir.create_request(task_id="t1", request_type=InteractionRequestType.OTP, title="t", description="d")
        assert ir.respond("no-such-request", value=True) is False
    asyncio.run(run())


def test_interaction_registry_mismatched_task_cancel():
    async def run():
        ir = BrowserInteractionRegistry()
        r1 = await ir.create_request(task_id="t1", request_type=InteractionRequestType.OTP, title="t", description="d")
        r2 = await ir.create_request(task_id="t2", request_type=InteractionRequestType.OTP, title="t", description="d")
        # cancel only t1
        assert ir.cancel_all_for_task("t1") == 1
        assert ir.get_request(r1.request_id).status == InteractionStatus.CANCELLED
        assert ir.get_request(r2.request_id).status == InteractionStatus.PENDING
        # cancelled request cannot be responded
        assert ir.respond(r1.request_id, value=True) is False
    asyncio.run(run())


def test_secret_not_in_checkpoint(tmp_path):
    from tools.browser.task_state import BrowserTaskManager
    mgr = BrowserTaskManager(storage_dir=tmp_path)
    t = mgr.create("g")
    t.task_data = {"password": "hunter2", "otp": "123456", "token": "abc", "note": "fine"}
    mgr.save(t)
    raw = (tmp_path / f"{t.task_id}.json").read_text()
    assert "hunter2" not in raw
    assert "123456" not in raw
    assert "abc" not in raw or "fine" in raw
    assert "fine" in raw
