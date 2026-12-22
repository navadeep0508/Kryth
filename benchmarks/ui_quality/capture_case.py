"""Capture one HTML page at benchmark viewports, with real WebView2.

Each viewport gets its own page open (exact CSS size), live viewport read,
real PNG, live computed styles, DOM audit and a token-aware typography audit.
Evidence goes to a run directory that is unique to this run, and the manifest
records the HTML SHA-256, the model, the viewport, the DPR and every screenshot
SHA-256. The HTML is hashed again after the last capture; a changed file fails
the run, because then the images do not all belong to the same page.

Frozen baseline/phase evidence is never written to.

Usage:
    python benchmarks/ui_quality/capture_case.py \
        --case saas_landing --pass refined \
        --html benchmarks/ui_quality/refined/saas_landing.html
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ui_quality.audit_page import audit  # noqa: E402
from benchmarks.ui_quality.live_desktop_capture import run  # noqa: E402
from benchmarks.ui_quality.run_isolation import (  # noqa: E402
    ArtifactError,
    CaptureManifest,
    CaseLock,
    allocate_run_dir,
    assert_not_frozen,
    is_frozen,
    sha256_file,
    write_json_atomic,
)

EVIDENCE_ROOT = ROOT / "benchmarks" / "ui_quality" / "evidence" / "phase31"
LOCK_ROOT = ROOT / "benchmarks" / "ui_quality" / ".locks"

# (label, expect_w, expect_h, request_w, request_h). The child webview rounds
# a fractional pane up by 1 CSS px at DPR 1.25, so a sub-768 pane is asked for
# one pixel less to obtain the exact CSS viewport; the live value is verified.
VIEWPORTS: tuple[tuple[str, int, int, int, int], ...] = (
    ("desktop", 1440, 900, 1440, 900),
    ("tablet", 768, 1024, 768, 1024),
    ("mobile", 390, 844, 389, 844),
    ("w430", 430, 932, 429, 932),
    ("w480", 480, 932, 479, 932),
    ("w640", 640, 1024, 639, 1024),
    ("landscape", 844, 390, 844, 389),
)


def summarize(evidence: dict[str, Any], audit_data: dict[str, Any]) -> dict[str, Any]:
    shot = evidence.get("screenshot") or {}
    styles = evidence.get("computed_styles") or {}
    return {
        "png": {
            "ok": shot.get("ok"),
            "width": shot.get("width"),
            "height": shot.get("height"),
            "bytes": shot.get("byte_length"),
            "sha256": shot.get("sha256"),
            "blank": (shot.get("image") or {}).get("blank"),
            "problems": shot.get("problems"),
        },
        "live_viewport_before_capture": evidence.get("live_viewport_before_capture"),
        "capture_viewport": (shot.get("live_viewport") or {}),
        "device_pixel_ratio": shot.get("device_pixel_ratio"),
        "document": styles.get("document"),
        "elements": styles.get("collected_count"),
        "style_issues": styles.get("issues"),
        "typography": audit_data.get("typography_summary"),
        "counts_by_code": audit_data.get("counts_by_code"),
        "unsupported_contrast": len(
            (audit_data.get("findings_by_code") or {}).get("contrast-unsupported", [])
        ),
        "findings": {
            code: [item.get("message") for item in items]
            for code, items in (audit_data.get("findings_by_code") or {}).items()
        },
        "sizes": (audit_data.get("observed") or {}).get("font_size_counts"),
        "dom_audit_ok": bool(evidence.get("dom_audit_payload")),
    }


def _generation_identity(case_id: str) -> tuple[str | None, str | None]:
    path = ROOT / "benchmarks" / "ui_quality" / "cases" / case_id / "generation.json"
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None, None
    return data.get("generation_id"), data.get("model")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    parser.add_argument("--pass", dest="pass_name", default="baseline")
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Explicit output directory. Defaults to a new isolated run directory.",
    )
    parser.add_argument("--debug-port", type=int, default=9333)
    parser.add_argument(
        "--viewports",
        default="desktop,tablet,mobile",
        help="Comma list from: " + ",".join(label for label, *_ in VIEWPORTS),
    )
    args = parser.parse_args()

    wanted = [value.strip() for value in args.viewports.split(",") if value.strip()]
    unknown = [label for label in wanted if label not in {item[0] for item in VIEWPORTS}]
    if unknown:
        print(f"Unknown viewports: {unknown}", file=sys.stderr)
        return 2

    html = args.html.resolve()
    if not html.is_file():
        print(f"HTML file does not exist: {html}", file=sys.stderr)
        return 2

    if args.out_dir is not None:
        out_dir = args.out_dir.resolve()
        if is_frozen(out_dir):
            print(f"Refusing to write into frozen evidence: {out_dir}", file=sys.stderr)
            return 2
        out_dir.mkdir(parents=True, exist_ok=True)
    else:
        out_dir = allocate_run_dir(EVIDENCE_ROOT / "capture", args.case, args.pass_name)

    assert_not_frozen(out_dir)

    html_sha = sha256_file(html)
    html_bytes = html.stat().st_size
    generation_id, model = _generation_identity(args.case)
    manifest = CaptureManifest(
        case_id=args.case,
        run_id=out_dir.name,
        pass_name=args.pass_name,
        html_path=str(html),
        html_sha256=html_sha,
        html_bytes=html_bytes,
        generation_id=generation_id,
        model=model,
    )
    report: dict[str, Any] = {"viewports": {}, "run_dir": str(out_dir)}

    try:
        with CaseLock(LOCK_ROOT, args.case, args.pass_name):
            for label, width, height, req_w, req_h in VIEWPORTS:
                if label not in wanted:
                    continue
                name = f"{args.case}_{args.pass_name}_{label}"
                evidence = asyncio.run(
                    run(
                        args.debug_port,
                        page_file=html,
                        name=name,
                        out_dir=out_dir,
                        width=width,
                        height=height,
                        request_width=req_w,
                        request_height=req_h,
                        tab_id=f"tab-{args.case}-{args.pass_name}-{label}"[:40],
                    )
                )
                styles_path = out_dir / f"{name}_computed_styles.json"
                audit_data: dict[str, Any] = {}
                if styles_path.exists():
                    audit_data = audit(styles_path)
                    (out_dir / f"{name}_typography_audit.json").write_text(
                        json.dumps(audit_data, indent=2, ensure_ascii=False), encoding="utf-8"
                    )
                summary = summarize(evidence, audit_data)
                summary["requested_css_viewport"] = {"width": width, "height": height}
                summary["requested_pane_bounds"] = {"width": req_w, "height": req_h}
                report["viewports"][label] = summary
                shot = evidence.get("screenshot") or {}
                capture_viewport = shot.get("live_viewport") or {}
                manifest.add_viewport(
                    label=label,
                    css_viewport={
                        "width": capture_viewport.get("width") or width,
                        "height": capture_viewport.get("height") or height,
                    },
                    device_pixel_ratio=shot.get("device_pixel_ratio"),
                    screenshot_path=shot.get("path"),
                    screenshot_sha256=shot.get("sha256"),
                    screenshot_bytes=shot.get("byte_length"),
                    ok=bool(shot.get("ok")),
                    extra={
                        "requested_css_viewport": {"width": width, "height": height},
                        "png": {"width": shot.get("width"), "height": shot.get("height")},
                        "capture_timestamp_ms": shot.get("capture_timestamp_ms"),
                    },
                )
                if not shot.get("path"):
                    manifest.problems.append(f"{label}: no screenshot file was produced")
                elif not shot.get("ok"):
                    manifest.problems.append(
                        f"{label}: {(shot.get('problems') or ['capture not ok'])[0]}"
                    )

            # The page that was captured must still be the page that was hashed.
            try:
                after = sha256_file(html)
            except ArtifactError as exc:
                after = ""
                manifest.problems.append(str(exc))
            manifest.html_sha256_after = after
            manifest.html_unchanged = after == html_sha
            if not manifest.html_unchanged:
                manifest.problems.append(
                    "html-changed: the HTML file changed while captures were running; "
                    "this evidence set is mixed and not usable."
                )
    except ArtifactError as exc:
        manifest.problems.append(str(exc))

    report["manifest"] = manifest.to_dict()
    report["failures"] = manifest.problems
    write_json_atomic(out_dir / "capture_manifest.json", manifest.to_dict())
    write_json_atomic(out_dir / f"{args.case}_{args.pass_name}_viewports.json", report)
    print(json.dumps(report, indent=2, ensure_ascii=False)[:14000])
    print(f"\nrun dir: {out_dir}")
    return 0 if manifest.complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
