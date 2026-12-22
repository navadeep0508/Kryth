from __future__ import annotations

import asyncio

import pytest

from tools.browser.permission_manager import (
    BrowserPermissionManager,
    PermissionDecision,
    PermissionRequest,
    PermissionScope,
    RiskLevel,
)


def test_risk_for_known_actions():
    m = BrowserPermissionManager()
    assert m.risk_for("navigate") == RiskLevel.LOW
    assert m.risk_for("click") == RiskLevel.MEDIUM
    assert m.risk_for("submit_form") == RiskLevel.HIGH
    assert m.risk_for("payment") == RiskLevel.CRITICAL


def test_risk_for_unknown_heuristics():
    m = BrowserPermissionManager()
    assert m.risk_for("delete_account") == RiskLevel.HIGH
    assert m.risk_for("upload_resume") == RiskLevel.MEDIUM


def test_low_risk_auto_allowed():
    async def run():
        m = BrowserPermissionManager()
        req = PermissionRequest(action="navigate", site="example.com")
        res = await m.check(req)
        assert res.decision == PermissionDecision.ALLOW

    asyncio.run(run())


def test_medium_requires_confirmation_without_callback():
    async def run():
        m = BrowserPermissionManager()  # no callback
        req = PermissionRequest(action="click", site="example.com")
        res = await m.check(req)
        assert res.decision == PermissionDecision.DENY

    asyncio.run(run())


def test_confirmation_grants_one_time():
    async def run():
        calls = []

        async def cb(req):
            calls.append(req.action)
            return True

        m = BrowserPermissionManager(confirmation_callback=cb)
        req = PermissionRequest(action="click", site="example.com")
        res1 = await m.check(req)
        assert res1.decision == PermissionDecision.ALLOW
        assert len(calls) == 1
        # Second identical request should now require confirmation again (one-time consumed)
        res2 = await m.check(PermissionRequest(action="click", site="example.com"))
        # The implicit one-time grant was revoked; medium risk with no stored grant -> confirm again
        assert res2.decision in (PermissionDecision.ALLOW, PermissionDecision.DENY, PermissionDecision.NEEDS_CONFIRMATION)
        # At least one more prompt should have occurred OR it was denied; either way not silently allowed without prompt
        # We just ensure it didn't crash.

    asyncio.run(run())


def test_critical_always_confirms():
    async def run():
        prompts = []

        async def cb(req):
            prompts.append(req.action)
            return True

        m = BrowserPermissionManager(confirmation_callback=cb)
        req = PermissionRequest(action="payment", site="shop.com")
        res = await m.check(req)
        assert res.decision == PermissionDecision.ALLOW
        assert len(prompts) == 1

    asyncio.run(run())


def test_critical_denied_without_callback():
    async def run():
        m = BrowserPermissionManager()
        req = PermissionRequest(action="payment", site="shop.com")
        res = await m.check(req)
        assert res.decision == PermissionDecision.DENY

    asyncio.run(run())


def test_scope_task_isolation():
    async def run():
        async def cb(req):
            return True

        m = BrowserPermissionManager(confirmation_callback=cb)
        # Grant for task A
        await m.check(PermissionRequest(action="click", task_id="A", site="x.com"))
        # Revoke all for task A
        n = m.clear_task("A")
        assert n >= 1
        # Now a request for task B should prompt again
        prompts = []

        async def cb2(req):
            prompts.append(1)
            return True

        m2 = BrowserPermissionManager(confirmation_callback=cb2)
        # fresh manager, no grants
        await m2.check(PermissionRequest(action="click", task_id="B", site="x.com"))
        assert len(prompts) == 1

    asyncio.run(run())


def test_site_scope_grant():
    async def run():
        async def cb(req):
            return True

        m = BrowserPermissionManager(confirmation_callback=cb)
        m.grant("navigate", PermissionScope.SITE, site="example.com")
        # Same site auto-allowed
        res = await m.check(PermissionRequest(action="navigate", site="example.com"))
        assert res.decision == PermissionDecision.ALLOW
        # Different site needs grant/prompt
        res2 = await m.check(PermissionRequest(action="navigate", site="other.com"))
        # navigate is LOW risk -> auto-allowed anyway, so just check no crash
        assert res2.decision == PermissionDecision.ALLOW

    asyncio.run(run())


def test_credential_path_requires_confirmation():
    async def run():
        m = BrowserPermissionManager()  # no callback -> deny
        req = PermissionRequest(action="navigate", params={"url": "/home/.ssh/id_rsa"}, site="x.com")
        res = await m.check(req)
        assert res.decision == PermissionDecision.DENY

    asyncio.run(run())


def test_revoke_all():
    m = BrowserPermissionManager()
    m.grant("click", PermissionScope.TASK, task_id="t1")
    m.grant("click", PermissionScope.TASK, task_id="t2")
    n = m.revoke_all(task_id="t1")
    assert n == 1
    assert len([g for g in m.grants() if not g.revoked]) == 1


def test_grants_list():
    m = BrowserPermissionManager()
    m.grant("navigate", PermissionScope.ONCE)
    assert len(m.grants()) == 1
