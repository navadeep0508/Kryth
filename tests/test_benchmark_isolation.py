"""Artifact isolation and CTA classification tests (Phase 3.1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.ui_quality.responsive_probe import classify_cta
from benchmarks.ui_quality.run_isolation import (
    ArtifactChangedError,
    ArtifactError,
    CaptureManifest,
    CaseLock,
    ConcurrentRunError,
    allocate_run_dir,
    assert_not_frozen,
    is_frozen,
    sha256_file,
    verify_html_unchanged,
    write_json_atomic,
)


# -- frozen evidence -------------------------------------------------------


def test_phase30_and_baseline_are_frozen(tmp_path: Path):
    assert is_frozen(tmp_path / "benchmarks" / "ui_quality" / "evidence" / "phase30" / "x.png")
    assert is_frozen(tmp_path / "benchmarks" / "ui_quality" / "baseline" / "y.png")
    assert not is_frozen(tmp_path / "benchmarks" / "ui_quality" / "evidence" / "phase31" / "x.png")


def test_assert_not_frozen_refuses_baseline_writes(tmp_path: Path):
    frozen = tmp_path / "evidence" / "phase30" / "case" / "shot.png"
    with pytest.raises(ArtifactError):
        assert_not_frozen(frozen)
    assert_not_frozen(tmp_path / "evidence" / "phase31" / "shot.png")


# -- run directories -------------------------------------------------------


def test_two_runs_never_share_a_directory(tmp_path: Path):
    first = allocate_run_dir(tmp_path, "case", "refined")
    second = allocate_run_dir(tmp_path, "case", "refined")
    assert first != second
    assert first.is_dir() and second.is_dir()
    assert first.parent == second.parent


def test_run_directories_are_per_case_and_pass(tmp_path: Path):
    a = allocate_run_dir(tmp_path, "case_a", "baseline")
    b = allocate_run_dir(tmp_path, "case_a", "refined")
    c = allocate_run_dir(tmp_path, "case_b", "refined")
    assert len({a.parent, b.parent, c.parent}) == 3


def test_concurrent_run_on_same_case_is_refused(tmp_path: Path):
    with CaseLock(tmp_path, "case", "refined"):
        with pytest.raises(ConcurrentRunError) as exc:
            with CaseLock(tmp_path, "case", "refined"):
                pass
        assert "already running" in str(exc.value)
    # The lock is released afterwards.
    with CaseLock(tmp_path, "case", "refined"):
        assert True


def test_different_passes_can_run_at_the_same_time(tmp_path: Path):
    with CaseLock(tmp_path, "case", "baseline"):
        with CaseLock(tmp_path, "case", "refined"):
            assert True


# -- HTML hash stability ---------------------------------------------------


def test_verify_html_unchanged_detects_a_rewrite(tmp_path: Path):
    page = tmp_path / "page.html"
    page.write_text("<html><body>one</body></html>", encoding="utf-8")
    digest = sha256_file(page)
    verify_html_unchanged(page, digest)
    page.write_text("<html><body>two</body></html>", encoding="utf-8")
    with pytest.raises(ArtifactChangedError) as exc:
        verify_html_unchanged(page, digest)
    assert "changed during the run" in str(exc.value)


def test_missing_html_is_an_error_not_an_empty_hash(tmp_path: Path):
    with pytest.raises(ArtifactError):
        sha256_file(tmp_path / "absent.html")


# -- manifests -------------------------------------------------------------


def _manifest(**overrides) -> CaptureManifest:
    base = CaptureManifest(
        case_id="case",
        run_id="run-1",
        pass_name="refined",
        html_path="page.html",
        html_sha256="a" * 64,
        html_bytes=1000,
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def test_manifest_records_identity_and_viewport_fields(tmp_path: Path):
    manifest = _manifest(generation_id="gen-1", model="test-model")
    manifest.add_viewport(
        label="w390",
        css_viewport={"width": 390, "height": 844},
        device_pixel_ratio=1.25,
        screenshot_path="shot.png",
        screenshot_sha256="b" * 64,
        screenshot_bytes=1234,
        ok=True,
    )
    manifest.html_sha256_after = manifest.html_sha256
    manifest.html_unchanged = True
    data = manifest.to_dict()
    assert data["generation_id"] == "gen-1"
    assert data["model"] == "test-model"
    assert data["viewports"][0]["css_viewport"] == {"width": 390, "height": 844}
    assert data["viewports"][0]["device_pixel_ratio"] == 1.25
    assert data["viewports"][0]["screenshot_sha256"] == "b" * 64
    assert data["complete"] is True


def test_manifest_with_a_missing_screenshot_is_not_complete():
    manifest = _manifest()
    manifest.add_viewport(
        label="w390",
        css_viewport={"width": 390, "height": 844},
        device_pixel_ratio=1.25,
        screenshot_path=None,
        screenshot_sha256=None,
        screenshot_bytes=None,
        ok=False,
    )
    manifest.html_unchanged = True
    assert manifest.complete is False


def test_manifest_with_changed_html_is_not_complete():
    manifest = _manifest()
    manifest.html_unchanged = False
    manifest.problems.append("html-changed")
    assert manifest.complete is False


def test_write_json_atomic_leaves_no_temp_files(tmp_path: Path):
    target = write_json_atomic(tmp_path / "record.json", {"ok": True})
    assert target.exists()
    assert not list(tmp_path.glob("*.tmp"))


# -- CTA destinations ------------------------------------------------------


def test_placeholder_links_are_invalid(tmp_path: Path):
    for href in ("#", "", "javascript:void(0)"):
        verdict = classify_cta(href, "http://127.0.0.1/page.html", {"main"}, tmp_path, "page.html")
        assert verdict["status"] == "placeholder", href


def test_javascript_url_is_invalid(tmp_path: Path):
    verdict = classify_cta("javascript:alert(1)", "javascript:alert(1)", set(), tmp_path, "page.html")
    assert verdict["status"] == "invalid"


def test_in_page_anchor_must_resolve(tmp_path: Path):
    ok = classify_cta("#main", "http://127.0.0.1/page.html#main", {"main"}, tmp_path, "page.html")
    assert ok["status"] == "in-page-ok"
    missing = classify_cta("#pricing", "http://127.0.0.1/page.html#pricing", {"main"}, tmp_path, "page.html")
    assert missing["status"] == "invalid"


def test_relative_target_must_exist_next_to_the_page(tmp_path: Path):
    missing = classify_cta("pricing.html", "http://127.0.0.1/pricing.html", set(), tmp_path, "page.html")
    assert missing["status"] == "missing-file"
    (tmp_path / "pricing.html").write_text("<html></html>", encoding="utf-8")
    present = classify_cta("pricing.html", "http://127.0.0.1/pricing.html", set(), tmp_path, "page.html")
    assert present["status"] == "local-file-ok"


def test_external_url_is_reported_as_unverified_not_valid(tmp_path: Path):
    verdict = classify_cta("https://example.com", "https://example.com/", set(), tmp_path, "page.html")
    assert verdict["status"] == "external-unverified"
    assert "not tested" in verdict["detail"]


def test_contact_scheme_is_accepted(tmp_path: Path):
    verdict = classify_cta("mailto:a@b.c", "mailto:a@b.c", set(), tmp_path, "page.html")
    assert verdict["status"] == "contact-scheme"
