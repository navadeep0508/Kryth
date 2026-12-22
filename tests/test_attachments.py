"""Universal attachment system tests: transfer, registry, processing, RPC and agent context."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path
from unittest.mock import patch
import wave
import zipfile

import pytest

from config.config import Config, MCPServerConfig
from context.manager import ContextManager
from kryth.bridge.attachments import (
    AttachmentError,
    AttachmentRegistry,
    build_attachment_context,
    parse_attachment_manifest,
    process_attachment_file,
)
from kryth.bridge.protocol import BridgeEvent, parse_command
from kryth.bridge.service import KrythService

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nWQAAAAASUVORK5CYII="
)


def _make_pdf(text: str) -> bytes:
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 18 Tf 20 100 Td ({safe}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n".encode())
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def _make_docx(path: Path) -> None:
    from docx import Document

    doc = Document()
    doc.add_heading("Quarterly Report", level=1)
    doc.add_paragraph("DOCX attachment body text.")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    doc.save(str(path))


def _make_xlsx(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Budget" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Item</t></si><si><t>Cost</t></si><si><t>Server</t></si></sst>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData>"
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
            '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>42</v></c></row>'
            "</sheetData></worksheet>",
        )


def _make_pptx(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "ppt/slides/slide1.xml",
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Slide One Title</a:t></a:r></a:p>"
            "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        )
        archive.writestr(
            "ppt/slides/slide2.xml",
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Slide Two Detail</a:t></a:r></a:p>"
            "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        )


def _make_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("docs/hello.txt", "safe archive content")
        archive.writestr("../evil.txt", "path traversal content")


def _make_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 800)


def _mixed_files(tmp_path: Path) -> dict[str, dict[str, object]]:
    sources = tmp_path / "sources"
    sources.mkdir()
    files: dict[str, dict[str, object]] = {}

    def add(key: str, filename: str, mime: str, kind: str, writer) -> None:
        path = sources / filename
        if callable(writer):
            writer(path)
        elif isinstance(writer, str):
            path.write_text(writer, encoding="utf-8")
        else:
            path.write_bytes(writer)
        files[key] = {"path": path, "name": filename, "mime": mime, "type": kind}

    add("pdf", "report.pdf", "application/pdf", "file", _make_pdf("PDF attachment findings"))
    add("docx", "proposal.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "file", _make_docx)
    add("xlsx", "data.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "file", _make_xlsx)
    add("pptx", "deck.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation", "file", _make_pptx)
    add("png", "architecture.png", "image/png", "image", TINY_PNG)
    add("mp3", "voice.mp3", "audio/mpeg", "file", b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * 6)
    add("mp4", "clip.mp4", "video/mp4", "file", b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 32)
    add("zip", "bundle.zip", "application/zip", "file", _make_zip)
    add("py", "service.py", "text/x-python", "file", "def greet(name):\n    return f'hello {name}'\n")
    add("exe", "tool.exe", "application/vnd.microsoft.portable-executable", "file", b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64)
    add("unknown", "mystery.qz9x", "application/octet-stream", "file", b"\x00\x01\x02KRYTHBINARY\x00\xff" * 8)
    return files


async def _call(svc: KrythService, events: list[BridgeEvent], command: str, payload: dict, rid: str) -> dict:
    await svc.handle_command(parse_command({"id": rid, "type": command, "payload": payload}))
    result = next(
        ev for ev in events if ev.type == "command_result" and ev.request_id == rid
    )
    return result.data


async def _transfer_file(
    svc: KrythService,
    events: list[BridgeEvent],
    *,
    attachment_id: str,
    native_id: str,
    path: Path,
    name: str,
    mime: str,
    chunk_size: int = 64 * 1024,
) -> dict:
    raw = path.read_bytes()
    checksum = hashlib.sha256(raw).hexdigest()
    begin = await _call(
        svc,
        events,
        "attachment.begin",
        {
            "attachmentId": attachment_id,
            "name": name,
            "mimeType": mime,
            "sizeBytes": len(raw),
            "checksum": checksum,
        },
        f"begin-{attachment_id}",
    )
    assert begin["ok"] is True
    for offset in range(0, len(raw), chunk_size):
        chunk = raw[offset : offset + chunk_size]
        result = await _call(
            svc,
            events,
            "attachment.chunk",
            {
                "attachmentId": attachment_id,
                "offset": offset,
                "dataBase64": base64.b64encode(chunk).decode("ascii"),
            },
            f"chunk-{attachment_id}-{offset}",
        )
        assert result["ok"] is True
    finished = await _call(
        svc,
        events,
        "attachment.finish",
        {"attachmentId": attachment_id, "checksum": checksum},
        f"finish-{attachment_id}",
    )
    assert finished["ok"] is True
    record = finished["data"]["attachment"]
    assert record["transferStatus"] == "transferred"
    return {"record": record, "nativeId": native_id, "checksum": checksum, "size": len(raw)}


@pytest.mark.asyncio
async def test_universal_mixed_file_transfer_processing_and_agent_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    files = _mixed_files(tmp_path)
    registry = AttachmentRegistry(tmp_path / "backend_attachments")
    events: list[BridgeEvent] = []

    async def emit(event: BridgeEvent) -> None:
        events.append(event)

    config = Config(cwd=tmp_path)
    svc = KrythService(config, emit=emit)
    svc._attachment_registry = registry
    from types import SimpleNamespace

    async def _aexit(*_args):
        return None

    svc._agent = SimpleNamespace(session=None, __aexit__=_aexit)  # type: ignore[assignment]
    captured: dict[str, object] = {}

    async def fake_execute(message: str, images=None) -> None:  # noqa: ANN001
        captured["message"] = message
        captured["images"] = images

    svc._execute_turn = fake_execute  # type: ignore[method-assign]

    manifest: list[dict[str, object]] = []
    for index, (key, meta) in enumerate(files.items()):
        attachment_id = f"att-{key}"
        native_id = f"native-{key}"
        path = meta["path"]
        assert isinstance(path, Path)
        transferred = await _transfer_file(
            svc,
            events,
            attachment_id=attachment_id,
            native_id=native_id,
            path=path,
            name=str(meta["name"]),
            mime=str(meta["mime"]),
        )
        assert transferred["record"]["sizeBytes"] == path.stat().st_size
        assert transferred["record"]["checksum"] == hashlib.sha256(path.read_bytes()).hexdigest()
        stored = Path(
            registry.get(attachment_id)["stored_path"]  # type: ignore[index]
        )
        assert stored.is_file()
        assert stored.read_bytes() == path.read_bytes()
        manifest.append(
            {
                "id": attachment_id,
                "type": meta["type"],
                "label": meta["name"],
                "sourceId": native_id,
                "mimeType": meta["mime"],
                "sizeBytes": path.stat().st_size,
                "checksum": transferred["checksum"],
            }
        )

    submitted = await _call(
        svc,
        events,
        "submit_prompt",
        {"message": "Analyze all attached files", "attachments": manifest},
        "submit-mixed",
    )
    assert submitted["ok"] is True
    assert svc._turn_task is not None
    await svc._turn_task

    message = str(captured["message"])
    assert "<attachment_context>" in message
    for meta in files.values():
        assert f'label="{meta["name"]}"' in message
    assert "PDF attachment findings" in message
    assert "Quarterly Report" in message and "DOCX attachment body text." in message
    assert "[Sheet: Budget]" in message and "Server | 42" in message
    assert "[Slide 1]" in message and "Slide One Title" in message
    assert "[Slide 2]" in message and "Slide Two Detail" in message
    assert "def greet(name):" in message
    assert "Content extraction is unavailable for this format" in message
    assert "tool.exe" in message and "mystery.qz9x" in message
    assert "hello.txt" in message
    assert "evil.txt" not in message
    assert not (tmp_path / "evil.txt").exists()
    assert "sha256" not in message.lower() or "Checksum (SHA-256):" in message

    images = captured["images"]
    assert isinstance(images, list) and len(images) == 1
    assert images[0]["name"] == "architecture.png"
    assert images[0]["data_url"].startswith("data:image/png;base64,")

    statuses = {
        ev.data["id"]: ev.data
        for ev in events
        if ev.type == "attachment_status" and isinstance(ev.data, dict) and ev.data.get("processingStatus")
    }
    assert statuses["att-pdf"]["processingStatus"] == "ready"
    assert statuses["att-pdf"]["kind"] == "pdf"
    assert statuses["att-docx"]["processingStatus"] == "ready"
    assert statuses["att-xlsx"]["processingStatus"] == "ready"
    assert statuses["att-pptx"]["processingStatus"] == "ready"
    assert statuses["att-png"]["processingStatus"] == "ready"
    assert statuses["att-png"]["imageAvailable"] is True
    assert statuses["att-mp3"]["kind"] == "audio"
    assert statuses["att-mp4"]["kind"] == "video"
    assert statuses["att-zip"]["processingStatus"] == "ready"
    assert statuses["att-py"]["processingStatus"] == "ready"
    assert statuses["att-exe"]["processingStatus"] == "unsupported"
    assert statuses["att-exe"]["kind"] == "executable"
    assert statuses["att-unknown"]["processingStatus"] == "unsupported"
    assert statuses["att-unknown"]["kind"] == "binary"

    # Original files are never modified or deleted; EXE was never executed.
    for meta in files.values():
        path = meta["path"]
        assert isinstance(path, Path) and path.is_file()
    assert files["exe"]["path"].read_bytes().startswith(b"MZ")  # type: ignore[union-attr]

    # Attachment references persist in conversation storage.
    cm = ContextManager(config, None, [])
    cm.add_user_message(message, images=images)
    exported = cm.export_messages()
    assert any("<attachment_context>" in str(item.get("content")) for item in exported)
    restored = ContextManager(config, None, [])
    restored.restore_messages(exported)
    assert any("att-pdf" in str(item.get("content")) for item in restored.export_messages())

    # Backend cleanup removes its copies and staging, never original files.
    stored_paths = [Path(registry.get(record_id)["stored_path"]) for record_id in [f"att-{k}" for k in files]]  # type: ignore[index]
    await svc.close()
    assert not any(path.exists() for path in stored_paths)
    assert all(Path(meta["path"]).is_file() for meta in files.values())
    assert not list((tmp_path / "backend_attachments" / "transfers").glob("*"))


@pytest.mark.asyncio
async def test_non_file_attachment_adapters_and_contextual_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("tools.memory.store.get_data_dir", lambda: tmp_path / "memdata")
    from tools.memory.store import PersistentMemoryStore

    memory_store = PersistentMemoryStore(tmp_path)
    memory_id = memory_store.add("Project architecture uses a Python sidecar.", tags="architecture")
    assert memory_id is not None

    skill_dir = tmp_path / ".agents" / "skills" / "demo-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: Demo skill for attachments\n---\nSkill body.\n",
        encoding="utf-8",
    )

    events: list[BridgeEvent] = []

    async def emit(event: BridgeEvent) -> None:
        events.append(event)

    config = Config(cwd=tmp_path)
    config.mcp_servers["demo-mcp"] = MCPServerConfig(command="echo", enabled=False)
    svc = KrythService(config, emit=emit)
    svc._attachment_registry = AttachmentRegistry(tmp_path / "backend_attachments")
    from types import SimpleNamespace

    async def _aexit(*_args):
        return None

    svc._agent = SimpleNamespace(session=None, __aexit__=_aexit)  # type: ignore[assignment]
    captured: dict[str, object] = {}

    async def fake_execute(message: str, images=None) -> None:  # noqa: ANN001
        captured["message"] = message
        captured["images"] = images

    svc._execute_turn = fake_execute  # type: ignore[method-assign]

    manifest = [
        {
            "id": "elem-1",
            "type": "browser_element",
            "label": 'Ask KRYTH · "Submit"',
            "sourceId": "button.submit",
            "ref": None,
            "selector": "button.submit",
            "tag": "button",
            "role": "button",
            "text": "Submit",
            "accessible_name": "Submit",
            "bounds": {"x": 1, "y": 2, "width": 3, "height": 4},
            "url": "http://localhost:5173/",
            "attributes": {"id": "submit"},
        },
        {
            "id": "tab-1",
            "type": "browser_tab",
            "label": "Browser: Local application",
            "sourceId": "tab-001",
            "url": "http://localhost:5173/",
            "title": "Local application",
            "snapshot": "button Submit",
        },
        {
            "id": "memory-1",
            "type": "memory",
            "label": "Memory: Project architecture",
            "sourceId": str(memory_id),
        },
        {
            "id": "skill-1",
            "type": "skill",
            "label": "Skill: demo-skill",
            "sourceId": "demo-skill",
        },
        {
            "id": "mcp-1",
            "type": "mcp",
            "label": "MCP: demo-mcp",
            "sourceId": "demo-mcp",
        },
    ]
    submitted = await _call(
        svc,
        events,
        "submit_prompt",
        {"message": "Use all context resources", "attachments": manifest},
        "submit-context",
    )
    assert submitted["ok"] is True
    await svc._turn_task
    message = str(captured["message"])
    assert "<browser_element_context>" in message
    assert '"selector": "button.submit"' in message
    assert "<attachment_context>" in message
    assert 'type="browser_tab"' in message and "http://localhost:5173/" in message
    assert 'type="memory"' in message and "Project architecture uses a Python sidecar." in message
    assert 'type="skill"' in message and "Demo skill for attachments" in message
    assert 'type="mcp"' in message and 'transport: auto' in message and "enabled: False" in message
    # No duplicated contextual attachments, and legacy browser elements still tracked.
    assert len(svc._last_browser_elements) == 1
    assert [item["type"] for item in svc._last_attachment_manifest] == [
        "browser_element",
        "browser_tab",
        "memory",
        "skill",
        "mcp",
    ]


@pytest.mark.asyncio
async def test_attachment_transfer_integrity_errors_retry_abort_and_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    registry = AttachmentRegistry(tmp_path / "backend_attachments")
    events: list[BridgeEvent] = []

    async def emit(event: BridgeEvent) -> None:
        events.append(event)

    from types import SimpleNamespace

    svc = KrythService(Config(cwd=tmp_path), emit=emit)
    svc._attachment_registry = registry

    async def _aexit(*_args):
        return None

    svc._agent = SimpleNamespace(session=None, __aexit__=_aexit)  # type: ignore[assignment]

    raw = b"hello attachment world"
    data = base64.b64encode(raw[:5]).decode()
    begin = await _call(
        svc,
        events,
        "attachment.begin",
        {"attachmentId": "a1", "name": "file.bin", "mimeType": "application/octet-stream", "sizeBytes": len(raw)},
        "b1",
    )
    assert begin["ok"] is True
    first = await _call(svc, events, "attachment.chunk", {"attachmentId": "a1", "offset": 0, "dataBase64": data}, "c1")
    assert first["data"]["receivedBytes"] == 5
    # Idempotent retry of the same chunk is accepted.
    retry = await _call(svc, events, "attachment.chunk", {"attachmentId": "a1", "offset": 0, "dataBase64": data}, "c1r")
    assert retry["data"]["receivedBytes"] == 5
    # Different bytes at an old offset are rejected.
    mismatch = await _call(
        svc,
        events,
        "attachment.chunk",
        {"attachmentId": "a1", "offset": 0, "dataBase64": base64.b64encode(b"HELLO").decode()},
        "c1x",
    )
    assert mismatch["ok"] is False
    # Out-of-order chunk is rejected.
    out_of_order = await _call(
        svc,
        events,
        "attachment.chunk",
        {"attachmentId": "a1", "offset": 10, "dataBase64": base64.b64encode(b"xx").decode()},
        "c2",
    )
    assert out_of_order["ok"] is False
    # Complete transfer and fail checksum verification.
    second = await _call(
        svc,
        events,
        "attachment.chunk",
        {"attachmentId": "a1", "offset": 5, "dataBase64": base64.b64encode(raw[5:]).decode()},
        "c3",
    )
    assert second["ok"] is True
    bad_finish = await _call(
        svc, events, "attachment.finish", {"attachmentId": "a1", "checksum": "0" * 64}, "f1"
    )
    assert bad_finish["ok"] is False
    assert "Checksum mismatch" in bad_finish["message"]
    failed_record = registry.get("a1")
    assert failed_record and failed_record["transfer_status"] == "failed"

    # Abort cleans up a partial transfer staging file.
    await _call(
        svc,
        events,
        "attachment.begin",
        {"attachmentId": "a2", "name": "partial.bin", "sizeBytes": 10},
        "b2",
    )
    await _call(
        svc,
        events,
        "attachment.chunk",
        {"attachmentId": "a2", "offset": 0, "dataBase64": base64.b64encode(b"12345").decode()},
        "c2a",
    )
    temp = Path(registry.get("a2")["transfer_path"])  # type: ignore[index]
    assert temp.is_file()
    aborted = await _call(svc, events, "attachment.abort", {"attachmentId": "a2"}, "ab2")
    assert aborted["ok"] is True
    assert not temp.exists()
    assert registry.get("a2") is None

    # Oversized files are rejected by configured limit.
    monkeypatch.setenv("KRYTH_ATTACHMENT_MAX_BYTES", "10")
    too_big = await _call(
        svc,
        events,
        "attachment.begin",
        {"attachmentId": "a3", "name": "big.bin", "sizeBytes": 11},
        "b3",
    )
    assert too_big["ok"] is False
    assert "limit" in too_big["message"].lower()

    # Manifest without completed transfer is rejected; no silent loss.
    monkeypatch.setenv("KRYTH_ATTACHMENT_MAX_BYTES", "1048576")
    submit = await _call(
        svc,
        events,
        "submit_prompt",
        {
            "message": "read this",
            "attachments": [{"id": "missing", "type": "file", "label": "missing.bin", "sourceId": "missing-native", "sizeBytes": 4}],
        },
        "submit-missing",
    )
    assert submit["ok"] is False
    assert "has not completed transfer" in submit["message"]
    await svc.close()


def test_processing_corrupted_files_and_archive_security(tmp_path: Path):
    corrupted_pdf = tmp_path / "broken.pdf"
    corrupted_pdf.write_bytes(b"%PDF-1.4\nthis is not a valid pdf")
    result = process_attachment_file(corrupted_pdf, "broken.pdf", "application/pdf")
    assert result.status in {"failed", "unsupported"}

    corrupted_png = tmp_path / "broken.png"
    corrupted_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)
    image_result = process_attachment_file(corrupted_png, "broken.png", "image/png")
    assert image_result.status == "ready"  # metadata-only if dimensions unknown, never rejected
    assert image_result.image_data_url is None

    hug_png = tmp_path / "huge.png"
    huge_header = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (30000).to_bytes(4, "big") + (30000).to_bytes(4, "big")
    hug_png.write_bytes(huge_header + b"\x00" * 16)
    huge_result = process_attachment_file(hug_png, "huge.png", "image/png")
    assert huge_result.status == "failed"
    assert "dimensions" in (huge_result.error or "").lower()

    archive_path = tmp_path / "secure.zip"
    _make_zip(archive_path)
    archive_result = process_attachment_file(archive_path, "secure.zip", "application/zip")
    assert archive_result.status == "ready"
    assert archive_result.metadata["extracted"] is False
    assert archive_result.metadata["unsafeEntriesSkipped"] == 1
    assert any(entry["name"] == "docs/hello.txt" for entry in archive_result.metadata["entries"])
    assert not any("evil" in entry["name"] for entry in archive_result.metadata["entries"])
    assert not (tmp_path / "evil.txt").exists()


@pytest.mark.asyncio
async def test_processing_timeout_is_per_attachment_and_preserves_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    registry = AttachmentRegistry(tmp_path / "backend_attachments")
    source = tmp_path / "slow.txt"
    source.write_bytes(b"slow content")
    raw = source.read_bytes()
    registry.begin("slow-1", "slow.txt", "text/plain", len(raw))
    registry.append_chunk("slow-1", 0, base64.b64encode(raw).decode())
    record = registry.finish("slow-1")
    assert record["transferStatus"] == "transferred"

    # Use a synchronous slow processor for the worker thread.
    import time as _time
    from kryth.bridge.attachments import ProcessingResult

    def slow_sync(path, name, mime=""):  # noqa: ANN001
        _time.sleep(0.5)
        return ProcessingResult(status="ready", kind="text", text="late")

    monkeypatch.setattr("kryth.bridge.attachments.process_attachment_file", slow_sync)
    prepared = await build_attachment_context(
        [
            {
                "id": "slow-1",
                "type": "file",
                "label": "slow.txt",
                "sourceId": "slow-1",
                "mimeType": "text/plain",
                "sizeBytes": len(raw),
                "checksum": record["checksum"],
            }
        ],
        registry=registry,
        timeout_seconds=0.05,
    )
    assert prepared["statuses"][0]["processingStatus"] == "failed"
    assert "timed out" in (prepared["statuses"][0]["error"] or "").lower()
    assert "transferred" in prepared["context"]
    assert registry.get("slow-1")["transfer_status"] == "transferred"
    stored_path = Path(registry.get("slow-1")["stored_path"])
    assert stored_path.is_file()
    registry.release_all()
    assert not stored_path.exists()
    assert registry.get("slow-1") is None


def test_parse_attachment_manifest_keeps_all_types_and_prevents_duplicates():
    item_template = {"label": "item", "sourceId": "src"}
    manifest = parse_attachment_manifest(
        [
            {**item_template, "id": "f1", "type": "file", "sizeBytes": 10},
            {**item_template, "id": "i1", "type": "image", "sizeBytes": 20},
            {**item_template, "id": "b1", "type": "browser_tab"},
            {**item_template, "id": "m1", "type": "memory", "sourceId": "7"},
            {**item_template, "id": "s1", "type": "skill", "sourceId": "react"},
            {**item_template, "id": "x1", "type": "mcp", "sourceId": "github"},
            {
                "id": "e1",
                "type": "browser_element",
                "sourceId": "button.submit",
                "selector": "button.submit",
                "tag": "button",
                "text": "Submit",
            },
            # Duplicate file reference must not be added twice.
            {**item_template, "id": "f1", "type": "file", "sizeBytes": 10},
            # Malformed browser element is dropped safely.
            {"type": "browser_element", "tag": "div"},
        ]
    )
    assert [entry["type"] for entry in manifest] == [
        "file",
        "image",
        "browser_tab",
        "memory",
        "skill",
        "mcp",
        "browser_element",
    ]
    assert manifest[0]["sourceId"] == "src"
    # Unknown file extensions are accepted; only attachment kind is validated.
    unknown = parse_attachment_manifest(
        [{"id": "u1", "type": "file", "label": "weird.qz9x", "sourceId": "native-u1", "mimeType": "application/x-weird"}]
    )
    assert len(unknown) == 1
    assert unknown[0]["label"] == "weird.qz9x"
