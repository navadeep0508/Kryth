from __future__ import annotations

from pathlib import Path

import pytest

from tools.browser.downloads import (
    DownloadManager,
    DownloadStatus,
    is_safe_destination,
    safe_filename,
    redact_url,
)
from tools.browser.uploads import validate_file_path, validate_file_selection
from tools.browser.forms import validate_field_value, FormField, detect_validation_errors
from tools.browser.navigation_recovery import assess_navigation
from tools.browser.verification import build_verification_result, VerificationStatus


def test_safe_filename():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("") == "download"
    assert safe_filename("a/b/c.txt") == "c.txt"


def test_is_safe_destination_traversal():
    assert is_safe_destination("/tmp/out.txt", allowed_root="/tmp") is True
    assert is_safe_destination("../secret.txt", allowed_root="/tmp") is False
    assert is_safe_destination("/etc/passwd", allowed_root="/tmp") is False


def test_download_verify_missing_file(tmp_path):
    dm = DownloadManager()
    rec = dm.start(filename="x.txt", destination=str(tmp_path / "nope.txt"))
    assert dm.complete(rec.download_id) is False
    assert rec.status == DownloadStatus.FAILED


def test_download_complete_verified(tmp_path):
    p = tmp_path / "f.txt"
    p.write_text("hi")
    dm = DownloadManager()
    rec = dm.start(filename="f.txt", destination=str(p))
    assert dm.complete(rec.download_id) is True
    assert rec.status == DownloadStatus.COMPLETED


def test_download_duplicate_filename(tmp_path):
    dm = DownloadManager()
    p = tmp_path / "f.txt"
    p.write_text("hi")
    assert dm.duplicate_safe_destination(str(p)) != str(p)


def test_redact_url():
    assert redact_url("https://example.com/path?token=secret") == "example.com"
    assert redact_url(None) is None


def test_upload_path_validation(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("hi")
    sel = validate_file_path(str(f))
    assert sel.exists is True
    assert sel.allowed is True
    sel2 = validate_file_path(str(tmp_path / "nope.txt"))
    assert sel2.allowed is False
    # traversal
    sel3 = validate_file_path(str(tmp_path / ".." / "x.txt"))
    assert sel3.allowed is False


def test_upload_multiple():
    sels = validate_file_selection(["a.txt", "b.txt"], multiple=False)
    assert len(sels) == 1


def test_form_validation():
    fld = FormField(ref="@e1", required=True, disabled=False, readonly=False)
    ok, err = validate_field_value(fld, "")
    assert ok is False
    ok2, _ = validate_field_value(fld, "value")
    assert ok2 is True
    ro = FormField(ref="@e2", readonly=True)
    ok3, _ = validate_field_value(ro, "x")
    assert ok3 is False
    errs = detect_validation_errors([fld])
    assert errs


def test_navigation_assessment():
    a = assess_navigation(expected_url="https://a.com", actual_url="https://b.com", ready_state="complete")
    assert a.unexpected_domain is True
    b = assess_navigation(actual_url="https://a.com", ready_state="loading")
    assert b.partial_load is True
    c = assess_navigation(actual_url="")
    assert c.failed_navigation is True


def test_verification_result():
    r = build_verification_result(action_id="a1", verified=True)
    assert r.verified is True
    assert r.verification_status == VerificationStatus.OUTCOME_VERIFIED
    r2 = build_verification_result(action_id="a2", uncertain=True)
    assert r2.verification_status == VerificationStatus.OUTCOME_UNCERTAIN
    r3 = build_verification_result(action_id="a3", failed=True)
    assert r3.verification_status == VerificationStatus.ACTION_FAILED
