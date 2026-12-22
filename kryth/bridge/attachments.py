"""Universal attachment registry, transfer validation and content processing.

The attachment layer is deliberately format-agnostic: every selected file is
registered and stored intact. Content extraction is a separate, bounded step
and a file is never rejected because a parser for its format is unavailable.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
from dataclasses import dataclass, field
import hashlib
import io
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import tarfile
import threading
import time
from typing import Any, Callable
from xml.etree import ElementTree
import zipfile

from config.loader import get_data_dir

DEFAULT_MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_CHUNK_BYTES = 2 * 1024 * 1024
MAX_TEXT_EXTRACT_BYTES = 2 * 1024 * 1024
MAX_EXTRACTED_CHARS = 120_000
MAX_CONTEXT_CHARS = 140_000
MAX_IMAGE_DIMENSION = 20_000
MAX_IMAGE_PIXELS = 100_000_000
MAX_IMAGE_VISION_BYTES = 10 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 2_000
MAX_ARCHIVE_UNCOMPRESSED = 200 * 1024 * 1024
MAX_ARCHIVE_DEPTH = 3
DEFAULT_PROCESS_TIMEOUT = 20.0

VALID_ATTACHMENT_TYPES = frozenset(
    {"file", "image", "browser_element", "browser_tab", "memory", "skill", "mcp"}
)
FILE_ATTACHMENT_TYPES = frozenset({"file", "image"})
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, "") or default)
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, "") or default)
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default


def max_file_bytes() -> int:
    return _env_int("KRYTH_ATTACHMENT_MAX_BYTES", DEFAULT_MAX_FILE_BYTES)


def process_timeout_seconds() -> float:
    return _env_float("KRYTH_ATTACHMENT_TIMEOUT", DEFAULT_PROCESS_TIMEOUT)


def content_char_limit() -> int:
    return _env_int("KRYTH_ATTACHMENT_TEXT_CHARS", MAX_EXTRACTED_CHARS)


class AttachmentError(Exception):
    """Attachment operation failed (never contains secret values)."""


@dataclass
class ProcessingResult:
    status: str = "ready"
    kind: str = "unknown"
    text: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    image_data_url: str | None = None


def _safe_filename(name: str) -> str:
    base = Path(str(name or "attachment").replace("\\", "/")).name.strip()
    base = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", base).strip(". ")
    if not base:
        base = "attachment.bin"
    return base[:180]


def _safe_id(value: Any) -> str:
    text = str(value or "").strip()
    if _ID_RE.match(text):
        return text
    raise AttachmentError("Invalid attachment identifier.")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def guess_mime(name: str, head: bytes | None = None) -> str:
    """Best-effort MIME hint. Never used to reject an attachment."""
    data = head or b""
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if len(data) >= 4 and data[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return "application/zip"
    if data.startswith(b"\x1f\x8b"):
        return "application/gzip"
    if data.startswith((b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")):
        return "audio/mpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "video/mp4"
    guessed, _encoding = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


class AttachmentRegistry:
    """Durable metadata registry plus bounded on-disk transfer staging."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root is not None else (get_data_dir() / "attachments")
        self.transfers_dir = self.root / "transfers"
        self.files_dir = self.root / "files"
        self.extracted_dir = self.root / "extracted"
        self.registry_path = self.root / "registry.json"
        self._lock = threading.RLock()
        self._records: dict[str, dict[str, Any]] = {}
        for directory in (self.root, self.transfers_dir, self.files_dir, self.extracted_dir):
            directory.mkdir(parents=True, exist_ok=True)
        self._load()
        self.cleanup_staging()

    def _load(self) -> None:
        if not self.registry_path.is_file():
            return
        try:
            data = json.loads(self.registry_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if isinstance(data, dict):
            records = data.get("attachments")
            if isinstance(records, dict):
                self._records = {
                    str(key): value for key, value in records.items() if isinstance(value, dict)
                }

    def _persist(self) -> None:
        payload = {"version": 1, "attachments": self._records}
        temporary = self.registry_path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.registry_path)
        except OSError:
            pass

    def cleanup_staging(self) -> None:
        with self._lock:
            if self.transfers_dir.is_dir():
                for entry in self.transfers_dir.iterdir():
                    try:
                        if entry.is_file():
                            entry.unlink()
                        elif entry.is_dir():
                            shutil.rmtree(entry, ignore_errors=True)
                    except OSError:
                        pass
            changed = False
            for record in list(self._records.values()):
                if record.get("transfer_status") == "pending":
                    self._records.pop(str(record.get("id")), None)
                    changed = True
            if changed:
                self._persist()

    @staticmethod
    def public_record(record: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": record.get("id"),
            "originalName": record.get("original_name"),
            "mimeType": record.get("mime_type"),
            "sizeBytes": record.get("size_bytes"),
            "transferStatus": record.get("transfer_status"),
            "processingStatus": record.get("processing_status"),
            "checksum": record.get("checksum"),
            "extractedRef": record.get("extracted_ref") or "",
            "error": record.get("error"),
            "lifecycle": record.get("lifecycle"),
        }

    def get(self, attachment_id: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._records.get(str(attachment_id))
            return dict(record) if record else None

    def list_public(self, ids: list[str] | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if ids is None:
                selected = list(self._records.values())
            else:
                selected = [self._records[item] for item in ids if item in self._records]
            return [self.public_record(record) for record in selected]

    def begin(
        self,
        attachment_id: str,
        name: str,
        mime_type: str,
        size_bytes: int,
        expected_checksum: str | None = None,
    ) -> dict[str, Any]:
        safe_id = _safe_id(attachment_id)
        if not isinstance(size_bytes, int) or size_bytes < 0:
            raise AttachmentError("File size must be a non-negative integer.")
        limit = max_file_bytes()
        if size_bytes > limit:
            raise AttachmentError(
                f"File exceeds the configured attachment limit ({limit // (1024 * 1024)} MB)."
            )
        clean_name = _safe_filename(name)
        mime = str(mime_type or "").strip() or guess_mime(clean_name)
        with self._lock:
            existing = self._records.get(safe_id)
            if existing and existing.get("transfer_status") == "transferred":
                return self.public_record(existing)
            transfer_path = self.transfers_dir / f"{safe_id}.part"
            try:
                with open(transfer_path, "wb"):
                    pass
            except OSError as exc:
                raise AttachmentError(f"Could not create transfer staging file: {exc}") from exc
            record = {
                "id": safe_id,
                "original_name": clean_name,
                "mime_type": mime[:200],
                "size_bytes": size_bytes,
                "expected_checksum": (expected_checksum or "").strip().lower()[:128] or None,
                "transfer_path": str(transfer_path),
                "stored_path": "",
                "extracted_ref": "",
                "checksum": "",
                "transfer_status": "transfer_pending",
                "processing_status": "pending",
                "lifecycle": "transfer_pending",
                "received_bytes": 0,
                "error": None,
                "created_at": time.time(),
            }
            self._records[safe_id] = record
            self._persist()
            return self.public_record(record)

    def append_chunk(
        self, attachment_id: str, offset: int, data_base64: str
    ) -> dict[str, Any]:
        safe_id = _safe_id(attachment_id)
        if not isinstance(offset, int) or offset < 0:
            raise AttachmentError("Invalid chunk offset.")
        if not isinstance(data_base64, str):
            raise AttachmentError("Chunk payload must be base64 text.")
        try:
            raw = base64.b64decode(data_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise AttachmentError("Chunk payload is not valid base64.") from exc
        if len(raw) > MAX_CHUNK_BYTES:
            raise AttachmentError("Chunk exceeds the maximum chunk size.")
        with self._lock:
            record = self._records.get(safe_id)
            if not record or record.get("transfer_status") != "transfer_pending":
                raise AttachmentError("Unknown or inactive attachment transfer.")
            received = int(record.get("received_bytes") or 0)
            size = int(record.get("size_bytes") or 0)
            path = Path(str(record.get("transfer_path") or ""))
            if offset > received:
                raise AttachmentError("Chunk is out of order.")
            if offset + len(raw) > size:
                raise AttachmentError("Chunk exceeds the declared attachment size.")
            if offset < received:
                # Idempotent retry of an already applied chunk.
                try:
                    with open(path, "rb") as handle:
                        handle.seek(offset)
                        existing = handle.read(len(raw))
                except OSError as exc:
                    raise AttachmentError(f"Could not verify retried chunk: {exc}") from exc
                if existing != raw:
                    raise AttachmentError("Retried chunk data does not match.")
                return {"transferId": safe_id, "receivedBytes": received, "eof": received >= size}
            try:
                with open(path, "ab") as handle:
                    handle.write(raw)
            except OSError as exc:
                raise AttachmentError(f"Could not write attachment chunk: {exc}") from exc
            received += len(raw)
            record["received_bytes"] = received
            self._persist()
            return {"transferId": safe_id, "receivedBytes": received, "eof": received >= size}

    def finish(self, attachment_id: str, checksum: str | None = None) -> dict[str, Any]:
        safe_id = _safe_id(attachment_id)
        with self._lock:
            record = self._records.get(safe_id)
            if not record or record.get("transfer_status") != "transfer_pending":
                raise AttachmentError("Unknown or inactive attachment transfer.")
            size = int(record.get("size_bytes") or 0)
            received = int(record.get("received_bytes") or 0)
            temp_path = Path(str(record.get("transfer_path") or ""))
            if received != size:
                self._fail_locked(record, f"Incomplete transfer: received {received} of {size} bytes.")
                raise AttachmentError(f"Incomplete transfer: received {received} of {size} bytes.")
            if not temp_path.is_file():
                self._fail_locked(record, "Transfer staging file is missing.")
                raise AttachmentError("Transfer staging file is missing.")
            actual = _sha256_file(temp_path)
            expected = str(checksum or record.get("expected_checksum") or "").strip().lower()
            if expected and actual != expected:
                self._fail_locked(record, "Checksum mismatch after transfer.")
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise AttachmentError("Checksum mismatch after transfer.")
            final_dir = self.files_dir / safe_id
            final_dir.mkdir(parents=True, exist_ok=True)
            final_path = final_dir / _safe_filename(str(record.get("original_name") or "attachment"))
            try:
                shutil.move(str(temp_path), str(final_path))
            except OSError as exc:
                self._fail_locked(record, f"Could not finalize attachment: {exc}")
                raise AttachmentError(f"Could not finalize attachment: {exc}") from exc
            record["stored_path"] = str(final_path)
            record["transfer_path"] = ""
            record["checksum"] = actual
            record["transfer_status"] = "transferred"
            record["lifecycle"] = "transferred"
            record["error"] = None
            self._persist()
            return self.public_record(record)

    def _fail_locked(self, record: dict[str, Any], error: str) -> None:
        record["transfer_status"] = "failed"
        record["lifecycle"] = "failed"
        record["error"] = error
        self._persist()

    def abort(self, attachment_id: str) -> bool:
        safe_id = _safe_id(attachment_id)
        with self._lock:
            record = self._records.pop(safe_id, None)
            if not record:
                return False
            temp = str(record.get("transfer_path") or "")
            if temp:
                try:
                    Path(temp).unlink(missing_ok=True)
                except OSError:
                    pass
            self._persist()
            return True

    def release(self, attachment_id: str) -> bool:
        safe_id = _safe_id(attachment_id)
        with self._lock:
            record = self._records.pop(safe_id, None)
            if not record:
                # Remove any orphaned files for this scoped id.
                for target in (
                    self.files_dir / safe_id,
                    self.transfers_dir / f"{safe_id}.part",
                ):
                    try:
                        if target.is_dir():
                            shutil.rmtree(target, ignore_errors=True)
                        elif target.exists():
                            target.unlink()
                    except OSError:
                        pass
                return False
            for raw in (record.get("stored_path"), record.get("transfer_path"), record.get("extracted_ref")):
                if raw:
                    try:
                        path = Path(str(raw))
                        if path.is_dir():
                            shutil.rmtree(path, ignore_errors=True)
                        elif path.exists():
                            path.unlink()
                    except OSError:
                        pass
            try:
                shutil.rmtree(self.files_dir / safe_id, ignore_errors=True)
            except OSError:
                pass
            self._persist()
            return True

    def cleanup(self) -> None:
        """Remove staging files; original user files are never touched."""
        with self._lock:
            self.cleanup_staging()

    def release_all(self) -> None:
        """Release every backend attachment copy; never touches original files."""
        with self._lock:
            for attachment_id in list(self._records):
                self.release(attachment_id)
            self.cleanup_staging()
            for directory in (self.files_dir, self.extracted_dir):
                try:
                    if directory.is_dir():
                        for entry in directory.iterdir():
                            if entry.is_dir():
                                shutil.rmtree(entry, ignore_errors=True)
                            else:
                                entry.unlink(missing_ok=True)
                except OSError:
                    pass

    def mark_processing(
        self,
        attachment_id: str,
        *,
        status: str,
        extracted_ref: str | None = None,
        error: str | None = None,
    ) -> None:
        with self._lock:
            record = self._records.get(str(attachment_id))
            if not record:
                return
            record["processing_status"] = status
            if extracted_ref is not None:
                record["extracted_ref"] = extracted_ref
            record["error"] = error
            lifecycle = {
                "ready": "ready",
                "unsupported": "ready",
                "failed": "ready",
                "pending": "transferred",
            }.get(status, "ready")
            if record.get("transfer_status") == "transferred":
                record["lifecycle"] = lifecycle
            self._persist()

    def write_extracted(self, attachment_id: str, text: str) -> str:
        safe_id = _safe_id(attachment_id)
        path = self.extracted_dir / f"{safe_id}.txt"
        try:
            path.write_text(text or "", encoding="utf-8")
            return str(path)
        except OSError:
            return ""


def _bounded_text(value: str, limit: int = MAX_EXTRACTED_CHARS) -> str:
    text = str(value or "")
    limit = max(200, min(limit, content_char_limit()))
    if len(text) <= limit:
        return text
    marker = f"\n...[content truncated: {len(text)} characters total]..."
    return text[: max(0, limit - len(marker))] + marker


def _read_head(path: Path, size: int = 8192) -> bytes:
    try:
        with open(path, "rb") as handle:
            return handle.read(size)
    except OSError:
        return b""


def _looks_binary(data: bytes) -> bool:
    if not data:
        return False
    if b"\x00" in data[:4096]:
        return True
    sample = data[:4096]
    printable = sum(1 for byte in sample if byte in (9, 10, 13) or 32 <= byte < 127)
    return printable / len(sample) < 0.75


def _decode_text_bytes(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "utf-8"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _read_text_bounded(path: Path, limit: int = MAX_TEXT_EXTRACT_BYTES) -> str:
    with open(path, "rb") as handle:
        data = handle.read(limit + 1)
    truncated = len(data) > limit
    data = data[:limit]
    text = _decode_text_bytes(data)
    if truncated:
        text = _bounded_text(text, content_char_limit())
        text += "\n...[file content truncated at configured extraction limit]..."
    else:
        text = _bounded_text(text, content_char_limit())
    return text


def _xml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xml_text(element: ElementTree.Element) -> str:
    return "".join(part.text or "" for part in element.iter() if _xml_local(part.tag) in {"t", "text"})


def _extract_pdf(path: Path) -> ProcessingResult:
    metadata: dict[str, Any] = {}
    pages: list[str] = []
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception:
                pass
        metadata["pages"] = len(reader.pages)
        info = getattr(reader, "metadata", None)
        if info:
            for key in ("title", "author", "subject", "creator", "producer"):
                value = getattr(info, key, None)
                if value:
                    metadata[key] = str(value)[:500]
        for index, page in enumerate(reader.pages):
            try:
                text = str(page.extract_text() or "").strip()
            except Exception as exc:
                text = f"[page {index + 1} text extraction failed: {exc}]"
            pages.append(f"[Page {index + 1}]\n{text}")
    except ImportError:
        return _extract_pdf_fallback(path, metadata)
    except Exception as exc:
        return ProcessingResult(
            status="failed",
            kind="pdf",
            metadata=metadata,
            error=f"Could not read PDF: {type(exc).__name__}: {exc}",
        )
    text = "\n\n".join(pages).strip()
    if not text:
        metadata["note"] = "No selectable text found; the PDF may contain scanned images."
    return ProcessingResult(status="ready", kind="pdf", text=_bounded_text(text), metadata=metadata)


def _extract_pdf_fallback(path: Path, metadata: dict[str, Any]) -> ProcessingResult:
    """Small fallback for environments without pypdf (uncompressed PDFs only)."""
    try:
        raw = path.read_bytes()[:MAX_TEXT_EXTRACT_BYTES]
    except OSError as exc:
        return ProcessingResult(status="failed", kind="pdf", error=str(exc), metadata=metadata)
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.DOTALL):
        stream = match.group(1)
        if b"/FlateDecode" in raw[: match.start()][-200:]:
            try:
                import zlib

                stream = zlib.decompress(stream)
            except Exception:
                continue
        text = stream.decode("latin-1", errors="ignore")
        parts = re.findall(r"\(([^()]*)\)\s*(?:Tj|TJ|\])", text)
        if not parts:
            parts = re.findall(r"<([0-9A-Fa-f]+)>\s*Tj", text)
        for part in parts[:2000]:
            chunks.append(part)
    metadata["pages"] = len(re.findall(rb"/Type\s*/Page[^s]", raw))
    extracted = " ".join(chunks).strip()
    if not extracted:
        metadata["note"] = "PDF text extraction requires the pypdf package for compressed or encoded PDFs."
        return ProcessingResult(status="unsupported", kind="pdf", metadata=metadata)
    return ProcessingResult(status="ready", kind="pdf", text=_bounded_text(extracted), metadata=metadata)


def _read_zip_member_bounded(archive: zipfile.ZipFile, name: str, limit: int) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > limit * 4:
        raise AttachmentError("Embedded document part exceeds extraction limit.")
    with archive.open(info) as handle:
        data = handle.read(limit + 1)
    return data[:limit]


def _extract_docx(path: Path) -> ProcessingResult:
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "word/document.xml" not in names:
                return ProcessingResult(status="unsupported", kind="docx", metadata={"note": "Not a valid DOCX package."})
            data = _read_zip_member_bounded(archive, "word/document.xml", MAX_TEXT_EXTRACT_BYTES)
            root = ElementTree.fromstring(data)
            lines: list[str] = []
            for element in root.iter():
                local = _xml_local(element.tag)
                if local == "p":
                    text = "".join(
                        node.text or ""
                        for node in element.iter()
                        if _xml_local(node.tag) in {"t", "tab"}
                    ).strip()
                    if text:
                        lines.append(text)
                elif local == "tbl":
                    rows: list[str] = []
                    for row in element.iter():
                        if _xml_local(row.tag) != "tr":
                            continue
                        cells: list[str] = []
                        for cell in row:
                            if _xml_local(cell.tag) == "tc":
                                cells.append(
                                    " ".join(
                                        "".join(n.text or "" for n in para.iter() if _xml_local(n.tag) == "t").strip()
                                        for para in cell.iter()
                                        if _xml_local(para.tag) == "p"
                                    ).strip()
                                )
                        if cells:
                            rows.append(" | ".join(cells))
                    if rows:
                        lines.append("\n".join(rows))
            return ProcessingResult(
                status="ready",
                kind="docx",
                text=_bounded_text("\n".join(lines)),
                metadata={"paragraphs": len(lines), "format": "docx"},
            )
    except Exception as exc:
        return ProcessingResult(status="failed", kind="docx", error=f"Could not read DOCX: {exc}")


def _extract_xlsx(path: Path) -> ProcessingResult:
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                try:
                    root = ElementTree.fromstring(
                        _read_zip_member_bounded(archive, "xl/sharedStrings.xml", MAX_TEXT_EXTRACT_BYTES)
                    )
                    for si in root.iter():
                        if _xml_local(si.tag) == "si":
                            shared.append("".join(t.text or "" for t in si.iter() if _xml_local(t.tag) == "t"))
                except Exception:
                    pass
            sheet_names: list[tuple[str, str]] = []
            try:
                workbook = ElementTree.fromstring(
                    _read_zip_member_bounded(archive, "xl/workbook.xml", 512 * 1024)
                )
                for sheet in workbook.iter():
                    if _xml_local(sheet.tag) == "sheet":
                        name = sheet.attrib.get("name") or f"Sheet{len(sheet_names) + 1}"
                        rid = next((v for k, v in sheet.attrib.items() if _xml_local(k) == "id"), "")
                        sheet_names.append((name, rid))
            except Exception:
                pass
            note = ""
            if not sheet_names:
                sheet_files = sorted(
                    name for name in names if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")
                )
                sheet_names = [(f"Sheet{index + 1}", path) for index, path in enumerate(sheet_files)]
                if not sheet_names:
                    return ProcessingResult(status="unsupported", kind="xlsx", metadata={"note": "No worksheets found."})
            # Map relationship ids to sheet paths.
            rels: dict[str, str] = {}
            if "xl/_rels/workbook.xml.rels" in names:
                try:
                    rel_root = ElementTree.fromstring(
                        _read_zip_member_bounded(archive, "xl/_rels/workbook.xml.rels", 512 * 1024)
                    )
                    for rel in rel_root.iter():
                        rid = rel.attrib.get("Id")
                        target = rel.attrib.get("Target")
                        if rid and target:
                            clean = target.lstrip("/")
                            rels[rid] = clean if clean.startswith("xl/") else f"xl/{clean}"
                except Exception:
                    pass
            sheets: list[str] = []
            total_rows = 0
            for index, (name, rid) in enumerate(sheet_names):
                member = rels.get(rid) or (
                    f"xl/worksheets/sheet{index + 1}.xml" if f"xl/worksheets/sheet{index + 1}.xml" in names else ""
                )
                if member not in names:
                    continue
                try:
                    sheet_root = ElementTree.fromstring(
                        _read_zip_member_bounded(archive, member, MAX_TEXT_EXTRACT_BYTES)
                    )
                except Exception:
                    continue
                rows_out: list[str] = []
                for row in sheet_root.iter():
                    if _xml_local(row.tag) != "row":
                        continue
                    values: list[str] = []
                    for cell in row:
                        if _xml_local(cell.tag) != "c":
                            continue
                        cell_type = cell.attrib.get("t", "")
                        if cell_type == "inlineStr":
                            value = "".join(t.text or "" for t in cell.iter() if _xml_local(t.tag) == "t")
                        else:
                            raw = next((v.text or "" for v in cell if _xml_local(v.tag) == "v"), "")
                            if cell_type == "s" and raw.isdigit():
                                idx = int(raw)
                                value = shared[idx] if 0 <= idx < len(shared) else ""
                            else:
                                value = raw
                        values.append(value)
                    if any(v.strip() for v in values):
                        rows_out.append(" | ".join(values))
                    if len(rows_out) >= 1000:
                        note = "Worksheet rows were truncated at 1000 rows per sheet."
                        break
                total_rows += len(rows_out)
                sheets.append(f"[Sheet: {name}]\n" + "\n".join(rows_out))
            metadata = {"sheets": [name for name, _ in sheet_names], "rows": total_rows, "format": "xlsx"}
            if note:
                metadata["note"] = note
            return ProcessingResult(
                status="ready",
                kind="xlsx",
                text=_bounded_text("\n\n".join(sheets)),
                metadata=metadata,
            )
    except Exception as exc:
        return ProcessingResult(status="failed", kind="xlsx", error=f"Could not read XLSX: {exc}")


def _extract_pptx(path: Path) -> ProcessingResult:
    try:
        with zipfile.ZipFile(path) as archive:
            names = sorted(
                name
                for name in archive.namelist()
                if re.match(r"ppt/slides/slide\d+\.xml$", name)
            )
            if not names:
                return ProcessingResult(status="unsupported", kind="pptx", metadata={"note": "No slides found."})
            names.sort(key=lambda name: int(re.search(r"slide(\d+)\.xml$", name).group(1)))  # type: ignore[union-attr]
            slides: list[str] = []
            for index, member in enumerate(names):
                try:
                    root = ElementTree.fromstring(
                        _read_zip_member_bounded(archive, member, MAX_TEXT_EXTRACT_BYTES)
                    )
                except Exception:
                    continue
                paragraphs = []
                for para in root.iter():
                    if _xml_local(para.tag) == "p":
                        text = "".join(t.text or "" for t in para.iter() if _xml_local(t.tag) == "t").strip()
                        if text:
                            paragraphs.append(text)
                slides.append(f"[Slide {index + 1}]\n" + "\n".join(paragraphs))
            return ProcessingResult(
                status="ready",
                kind="pptx",
                text=_bounded_text("\n\n".join(slides)),
                metadata={"slides": len(names), "format": "pptx"},
            )
    except Exception as exc:
        return ProcessingResult(status="failed", kind="pptx", error=f"Could not read PPTX: {exc}")


def _extract_odf(path: Path) -> ProcessingResult:
    try:
        with zipfile.ZipFile(path) as archive:
            if "content.xml" not in archive.namelist():
                return ProcessingResult(status="unsupported", kind="odf", metadata={"note": "No ODF content found."})
            root = ElementTree.fromstring(
                _read_zip_member_bounded(archive, "content.xml", MAX_TEXT_EXTRACT_BYTES)
            )
            blocks: list[str] = []
            for element in root.iter():
                local = _xml_local(element.tag)
                if local in {"p", "h"}:
                    text = "".join(element.itertext()).strip()
                    if text:
                        blocks.append(text)
                elif local == "table-row":
                    cells = ["".join(cell.itertext()).strip() for cell in element if _xml_local(cell.tag) == "table-cell"]
                    if any(cells):
                        blocks.append(" | ".join(cells))
            return ProcessingResult(
                status="ready",
                kind="odf",
                text=_bounded_text("\n".join(blocks)),
                metadata={"format": "odf"},
            )
    except Exception as exc:
        return ProcessingResult(status="failed", kind="odf", error=f"Could not read ODF: {exc}")


def _extract_rtf(path: Path) -> ProcessingResult:
    try:
        raw = _read_text_bounded(path)
    except OSError as exc:
        return ProcessingResult(status="failed", kind="rtf", error=str(exc))
    text = re.sub(r"\\par[d]?\b", "\n", raw)
    text = re.sub(r"\\tab\b", "\t", text)
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("{", "").replace("}", "")
    return ProcessingResult(status="ready", kind="rtf", text=_bounded_text(text.strip()), metadata={"format": "rtf"})


def _image_dimensions(data: bytes, mime: str) -> tuple[int | None, int | None]:
    if mime == "image/png" and len(data) >= 24:
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        return width, height
    if mime == "image/gif" and len(data) >= 10:
        return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    if mime == "image/bmp" and len(data) >= 26:
        return int.from_bytes(data[18:22], "little", signed=True), int.from_bytes(data[22:26], "little", signed=True)
    if mime == "image/jpeg":
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xFF:
                index += 1
                continue
            marker = data[index + 1]
            if marker in {0xD8, 0xD9, 0x01} or 0xD0 <= marker <= 0xD7:
                index += 2
                continue
            length = int.from_bytes(data[index + 2 : index + 4], "big")
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF} and index + 8 < len(data):
                height = int.from_bytes(data[index + 5 : index + 7], "big")
                width = int.from_bytes(data[index + 7 : index + 9], "big")
                return width, height
            if length <= 0:
                break
            index += 2 + length
    if mime == "image/webp" and len(data) >= 30:
        chunk = data[12:16]
        if chunk == b"VP8X":
            width = 1 + int.from_bytes(data[24:27], "little")
            height = 1 + int.from_bytes(data[27:30], "little")
            return width, height
        if chunk == b"VP8 " and len(data) >= 30:
            return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
        if chunk == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if mime == "image/tiff" and len(data) >= 8:
        endian = "II" if data[:2] == b"II" else "MM"
        offset = int.from_bytes(data[4:8], "little" if endian == "II" else "big")
        if offset + 2 <= len(data):
            count = int.from_bytes(data[offset : offset + 2], "little" if endian == "II" else "big")
            width = height = None
            for i in range(min(count, 64)):
                entry = offset + 2 + i * 12
                if entry + 12 > len(data):
                    break
                tag = int.from_bytes(data[entry : entry + 2], "little" if endian == "II" else "big")
                value = int.from_bytes(data[entry + 8 : entry + 12], "little" if endian == "II" else "big")
                if tag == 256:
                    width = value
                elif tag == 257:
                    height = value
            return width, height
    return None, None


def _process_image(path: Path, mime: str, size: int) -> ProcessingResult:
    head = _read_head(path, 1024 * 1024)
    if mime == "image/svg+xml" or head.lstrip().startswith(b"<svg") or b"<svg" in head[:2048]:
        try:
            root = ElementTree.fromstring(path.read_bytes()[:MAX_TEXT_EXTRACT_BYTES])
            metadata = {"format": "svg", "root": _xml_local(root.tag)}
            text = "".join(root.itertext()).strip()
            return ProcessingResult(
                status="ready",
                kind="image",
                text=_bounded_text(text),
                metadata=metadata,
            )
        except Exception as exc:
            return ProcessingResult(status="failed", kind="image", error=f"Invalid SVG image: {exc}", metadata={"mime": mime})
    width, height = _image_dimensions(head, mime)
    metadata: dict[str, Any] = {"format": mime, "width": width, "height": height}
    if width is not None and height is not None:
        if width <= 0 or height <= 0 or width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION or width * height > MAX_IMAGE_PIXELS:
            return ProcessingResult(
                status="failed",
                kind="image",
                metadata=metadata,
                error=f"Image dimensions exceed safe limits ({width}x{height}).",
            )
    if width is None and mime not in {"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp", "image/tiff"}:
        return ProcessingResult(
            status="unsupported",
            kind="image",
            metadata={**metadata, "note": "Image format metadata extraction is unavailable."},
        )
    image_data_url = None
    vision_mimes = {"image/png", "image/jpeg", "image/webp", "image/gif"}
    if mime in vision_mimes and size <= MAX_IMAGE_VISION_BYTES and width is not None and height is not None:
        try:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            image_data_url = f"data:{mime};base64,{encoded}"
        except OSError:
            image_data_url = None
    elif mime in {"image/bmp", "image/tiff"} and size <= MAX_IMAGE_VISION_BYTES:
        try:
            from PIL import Image  # type: ignore

            with Image.open(path) as image:
                image.thumbnail((2048, 2048))
                buffer = io.BytesIO()
                image.convert("RGB").save(buffer, format="PNG")
                w, h = image.size
                metadata["decodedWidth"] = w
                metadata["decodedHeight"] = h
                encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
                image_data_url = f"data:image/png;base64,{encoded}"
        except Exception:
            metadata["note"] = "Image format cannot be converted for the active model."
    elif not image_data_url:
        metadata["note"] = "Image is preserved but not sent as a vision block."
    return ProcessingResult(status="ready", kind="image", metadata=metadata, image_data_url=image_data_url)


def _parse_wav(path: Path) -> dict[str, Any]:
    import wave

    with wave.open(str(path), "rb") as wav:
        return {
            "channels": wav.getnchannels(),
            "sampleRate": wav.getframerate(),
            "sampleWidth": wav.getsampwidth(),
            "frames": wav.getnframes(),
            "durationSeconds": round(wav.getnframes() / float(wav.getframerate() or 1), 3),
        }


def _probe_media(path: Path) -> dict[str, Any]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    try:
        import subprocess

        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration,format_name:stream=codec_type,codec_name,width,height,sample_rate,channels",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0:
            data = json.loads(result.stdout.decode("utf-8", errors="replace") or "{}")
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _process_audio_video(path: Path, mime: str, ext: str) -> ProcessingResult:
    metadata: dict[str, Any] = {"format": ext.lstrip(".") or mime, "mime": mime}
    kind = "audio" if mime.startswith("audio/") or ext in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"} else "video"
    if ext == ".wav" or mime == "audio/wav":
        try:
            metadata.update(_parse_wav(path))
        except Exception as exc:
            metadata["note"] = f"WAV header could not be parsed: {exc}"
    probe = _probe_media(path)
    if probe:
        fmt = probe.get("format")
        if isinstance(fmt, dict):
            metadata["probeFormat"] = fmt
        streams = probe.get("streams")
        if isinstance(streams, list):
            metadata["streams"] = streams[:8]
    metadata["transcription"] = "unavailable"
    metadata["note"] = "Media metadata extracted. Transcription, frame extraction and deep analysis require a configured media capability."
    return ProcessingResult(status="ready", kind=kind, metadata=metadata)


def _inspect_zip(path: Path) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    total = 0
    unsafe = 0
    truncated = False
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if len(entries) >= MAX_ARCHIVE_ENTRIES:
                truncated = True
                break
            name = info.filename.replace("\\", "/")
            pure = Path(name)
            if pure.is_absolute() or ".." in pure.parts or re.match(r"^[A-Za-z]:", name):
                unsafe += 1
                continue
            total += max(0, int(info.file_size or 0))
            if total > MAX_ARCHIVE_UNCOMPRESSED:
                truncated = True
                break
            entries.append({"name": name[:300], "size": int(info.file_size or 0), "directory": info.is_dir()})
    return {
        "entries": entries,
        "entryCount": len(entries),
        "totalUncompressedBytes": total,
        "unsafeEntriesSkipped": unsafe,
        "truncated": truncated,
    }


def _inspect_tar(path: Path) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    total = 0
    unsafe = 0
    truncated = False
    with tarfile.open(path, "r:*") as archive:
        for member in archive:
            if len(entries) >= MAX_ARCHIVE_ENTRIES:
                truncated = True
                break
            name = member.name.replace("\\", "/")
            pure = Path(name)
            if pure.is_absolute() or ".." in pure.parts or re.match(r"^[A-Za-z]:", name):
                unsafe += 1
                continue
            total += max(0, int(member.size or 0))
            if total > MAX_ARCHIVE_UNCOMPRESSED:
                truncated = True
                break
            entries.append({"name": name[:300], "size": int(member.size or 0), "directory": member.isdir()})
    return {
        "entries": entries,
        "entryCount": len(entries),
        "totalUncompressedBytes": total,
        "unsafeEntriesSkipped": unsafe,
        "truncated": truncated,
    }


def _process_archive(path: Path, ext: str) -> ProcessingResult:
    metadata: dict[str, Any] = {"format": ext.lstrip("."), "extracted": False}
    try:
        if ext == ".zip" or zipfile.is_zipfile(path):
            metadata.update(_inspect_zip(path))
        elif ext in {".tar", ".tgz", ".gz"}:
            if ext == ".gz" and not path.name.lower().endswith(".tar.gz"):
                metadata["note"] = "GZIP archive preserved. Entry inspection requires a tar container or decompression."
                return ProcessingResult(status="ready", kind="archive", metadata=metadata)
            metadata.update(_inspect_tar(path))
        elif ext in {".rar", ".7z"}:
            metadata["note"] = f"{ext.upper()} archive preserved. Listing requires an optional archive library."
        else:
            metadata["note"] = "Archive preserved without automatic extraction."
    except Exception as exc:
        return ProcessingResult(
            status="failed",
            kind="archive",
            metadata=metadata,
            error=f"Archive inspection failed: {exc}",
        )
    metadata["securityNote"] = "Archive contents are never executed or automatically extracted."
    return ProcessingResult(status="ready", kind="archive", metadata=metadata)


_TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".csv", ".tsv", ".json", ".jsonc", ".json5",
    ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".env.example", ".xml", ".html", ".htm",
    ".css", ".scss", ".sass", ".less", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".py",
    ".pyw", ".java", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".rs", ".go", ".rb", ".php",
    ".cs", ".swift", ".kt", ".kts", ".scala", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".sql", ".graphql", ".gql", ".vue", ".svelte", ".astro", ".dockerfile", ".gitignore",
    ".gitattributes", ".editorconfig", ".makefile", ".cmake", ".gradle", ".properties", ".proto",
}


def _process_unknown_binary(path: Path, ext: str, kind: str = "binary") -> ProcessingResult:
    return ProcessingResult(
        status="unsupported",
        kind=kind,
        metadata={
            "extension": ext,
            "extraction": "unavailable",
            "note": "The original file is preserved and registered, but no safe content extractor is available for this format.",
        },
    )


def process_attachment_file(path: Path, original_name: str, mime_hint: str = "") -> ProcessingResult:
    """Extract supported content from a transferred file. Never executes it."""
    path = Path(path)
    name = str(original_name or path.name)
    ext = Path(name).suffix.lower()
    head = _read_head(path, 8192)
    mime = (mime_hint or "").strip().lower()
    if not mime or mime == "application/octet-stream":
        mime = guess_mime(name, head)
    try:
        size = path.stat().st_size
    except OSError as exc:
        return ProcessingResult(status="failed", error=f"Could not inspect file: {exc}")
    try:
        if ext == ".pdf" or head.startswith(b"%PDF"):
            return _extract_pdf(path)
        if ext == ".docx":
            return _extract_docx(path)
        if ext == ".xlsx":
            return _extract_xlsx(path)
        if ext == ".pptx":
            return _extract_pptx(path)
        if ext in {".odt", ".ods", ".odp"}:
            return _extract_odf(path)
        if ext == ".rtf":
            return _extract_rtf(path)
        if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".tiff", ".tif"} or mime.startswith("image/"):
            normalized = mime
            if ext == ".svg" and not normalized:
                normalized = "image/svg+xml"
            elif ext == ".tif":
                normalized = "image/tiff"
            return _process_image(path, normalized or guess_mime(name, head), size)
        if ext in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".mp4", ".mov", ".avi", ".mkv", ".webm"} or mime.startswith(("audio/", "video/")):
            return _process_audio_video(path, mime or guess_mime(name, head), ext)
        if ext in {".zip", ".tar", ".gz", ".tgz", ".rar", ".7z"} or head.startswith((b"PK\x03\x04", b"\x1f\x8b")):
            return _process_archive(path, ext)
        if ext in {".doc", ".xls", ".ppt"}:
            return ProcessingResult(
                status="unsupported",
                kind="office-legacy",
                metadata={
                    "extension": ext,
                    "note": "Legacy binary Office format preserved. Convert to DOCX/XLSX/PPTX for content extraction.",
                },
            )
        if ext in _TEXT_EXTENSIONS or (not _looks_binary(head) and not ext):
            text = _read_text_bounded(path)
            return ProcessingResult(
                status="ready",
                kind="text",
                text=text,
                metadata={"extension": ext, "lines": text.count("\n") + (1 if text else 0), "format": "text"},
            )
        if not _looks_binary(head):
            text = _read_text_bounded(path)
            if text.strip():
                return ProcessingResult(
                    status="ready",
                    kind="text",
                    text=text,
                    metadata={"extension": ext, "lines": text.count("\n") + (1 if text else 0), "format": "text"},
                )
        if ext in {".exe", ".dll", ".msi", ".apk", ".bin", ".com", ".so", ".dylib"}:
            kind = "executable"
        elif ext in {".psd", ".ai", ".fig", ".sketch", ".blend", ".obj", ".glb", ".gltf"}:
            kind = "design"
        elif ext in {".db", ".sqlite", ".sqlite3"}:
            kind = "database"
        else:
            kind = "binary"
        return _process_unknown_binary(path, ext, kind)
    except Exception as exc:
        return ProcessingResult(status="failed", kind="unknown", error=f"Processing error: {type(exc).__name__}: {exc}")


def parse_attachment_manifest(raw: Any) -> list[dict[str, Any]]:
    """Normalize all seven attachment kinds and drop malformed entries safely."""
    source = raw
    if isinstance(raw, dict):
        source = raw.get("attachments") if "attachments" in raw else raw.get("browser_elements")
    if not isinstance(source, list):
        return []
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in source:
        if not isinstance(item, dict):
            continue
        raw_type = item.get("type")
        att_type = str(raw_type or "file").strip().lower()
        if att_type not in VALID_ATTACHMENT_TYPES:
            continue
        label = str(
            item.get("label")
            or item.get("name")
            or item.get("accessible_name")
            or item.get("text")
            or item.get("sourceId")
            or item.get("source_id")
            or ""
        ).strip()[:400]
        source_id = str(
            item.get("sourceId")
            or item.get("source_id")
            or (item.get("id") if att_type not in FILE_ATTACHMENT_TYPES else "")
            or item.get("ref")
            or item.get("selector")
            or item.get("slug")
            or ""
        ).strip()[:300]
        att_id = str(item.get("id") or source_id or "").strip()[:128]
        if att_type in FILE_ATTACHMENT_TYPES:
            if not att_id or not source_id:
                continue
            att_id = _safe_id(att_id)
            source_id = _safe_id(source_id)
        elif att_type == "browser_element":
            selector = str(item.get("selector") or "").strip()
            ref = str(item.get("ref") or "").strip()
            tag = str(item.get("tag") or "").strip()
            if not tag or not (selector or ref):
                continue
            att_id = att_id or uuid.uuid4().hex
            dedupe = f"browser_element:{selector or ref}"
            if dedupe in seen:
                continue
            seen.add(dedupe)
            bounds = item.get("bounds")
            clean_bounds = (
                {
                    key: bounds.get(key)
                    for key in ("x", "y", "width", "height")
                    if isinstance(bounds.get(key), (int, float))
                }
                if isinstance(bounds, dict)
                else {}
            )
            attrs = item.get("attributes")
            clean_attrs = (
                {str(k): str(v)[:200] for k, v in list(attrs.items())[:16]}
                if isinstance(attrs, dict)
                else {}
            )
            normalized.append(
                {
                    "id": att_id,
                    "type": att_type,
                    "label": label or f"{tag} element",
                    "sourceId": source_id or selector or ref,
                    "ref": ref or None,
                    "selector": selector[:1000],
                    "tag": tag[:64],
                    "role": str(item.get("role") or "")[:64] or None,
                    "text": str(item.get("text") or "")[:400] or None,
                    "accessible_name": str(item.get("accessible_name") or "")[:400] or None,
                    "bounds": clean_bounds,
                    "url": str(item.get("url") or "")[:2000] or None,
                    "attributes": clean_attrs,
                    "tabId": str(item.get("tabId") or item.get("tab_id") or "")[:120] or None,
                    "comment": str(item.get("comment") or "")[:400] or None,
                }
            )
            continue
        if not att_id and not source_id:
            continue
        dedupe = f"{att_type}:{source_id or att_id}"
        if dedupe in seen:
            continue
        seen.add(dedupe)
        entry: dict[str, Any] = {
            "id": att_id,
            "type": att_type,
            "label": label or source_id or att_id,
            "sourceId": source_id or att_id,
        }
        if att_type in FILE_ATTACHMENT_TYPES:
            mime_type = str(item.get("mimeType") or item.get("mime_type") or "").strip()[:200]
            size_raw = item.get("sizeBytes", item.get("size_bytes"))
            size_bytes = int(size_raw) if isinstance(size_raw, (int, float)) and size_raw >= 0 else None
            checksum = str(item.get("checksum") or item.get("sha256") or "").strip().lower()[:128]
            entry.update(
                {
                    "mimeType": mime_type,
                    "sizeBytes": size_bytes,
                    "checksum": checksum,
                }
            )
        else:
            for key in ("url", "title", "tabId", "snapshot", "selector", "text", "tags"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    entry[key] = value.strip()[:2000]
        normalized.append(entry)
    return normalized


def _format_attachment_block(entry: dict[str, Any], lines: list[str]) -> str:
    header = " ".join(
        f'{key}="{str(value).replace(chr(34), chr(39))[:300]}"'
        for key, value in (
            ("type", entry.get("type")),
            ("id", entry.get("id")),
            ("sourceId", entry.get("sourceId")),
            ("label", entry.get("label")),
            ("mime", entry.get("mimeType") or ""),
            ("size", entry.get("sizeBytes") if entry.get("sizeBytes") is not None else ""),
            ("transfer", entry.get("transferStatus") or ""),
            ("processing", entry.get("processingStatus") or ""),
            ("checksum", entry.get("checksum") or ""),
        )
        if value not in (None, "")
    )
    body = "\n".join(lines).strip()
    return f"<attachment {header}>\n{body}\n</attachment>"


def _chunk_text(text: str, size: int = 8000) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)] or [""]


async def build_attachment_context(
    manifest: list[dict[str, Any]],
    *,
    registry: AttachmentRegistry,
    resolve_context: Callable[[dict[str, Any]], Any] | None = None,
    supports_vision: bool = True,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Validate transfers, process file attachments and build bounded context.

    Raises AttachmentError when a file/image attachment has not been
    transferred or fails checksum/size verification. Processing failures are
    recorded per attachment and never discard a transferred file.
    """
    context_blocks: list[str] = []
    images: list[dict[str, str]] = []
    statuses: list[dict[str, Any]] = []
    remaining = MAX_CONTEXT_CHARS
    timeout = timeout_seconds or process_timeout_seconds()

    for entry in manifest:
        att_type = entry.get("type")
        if att_type == "browser_element":
            continue
        if att_type not in FILE_ATTACHMENT_TYPES:
            detail_lines: list[str] = []
            resolved: Any = None
            if resolve_context is not None:
                try:
                    maybe = resolve_context(entry)
                    resolved = await maybe if asyncio.iscoroutine(maybe) else maybe
                except Exception as exc:
                    resolved = {"error": f"{type(exc).__name__}: {exc}"}
            if isinstance(resolved, dict):
                for key in ("name", "title", "url", "tabId", "scope", "description", "text", "transport", "enabled", "error"):
                    value = resolved.get(key)
                    if value not in (None, ""):
                        detail_lines.append(f"{key}: {str(value)[:1500]}")
            elif isinstance(resolved, str) and resolved.strip():
                detail_lines.append(resolved.strip()[:1500])
            else:
                detail_lines.append("Referenced context resource. Available through the KRYTH subsystem reference.")
            block = _format_attachment_block(
                {**entry, "transferStatus": "not_applicable", "processingStatus": "ready"},
                detail_lines,
            )
            if len(block) <= remaining:
                context_blocks.append(block)
                remaining -= len(block)
            statuses.append({"id": entry.get("id"), "type": att_type, "lifecycle": "ready", "processingStatus": "ready"})
            continue

        record = registry.get(str(entry.get("sourceId") or "")) or registry.get(str(entry.get("id") or ""))
        if not record or record.get("transfer_status") != "transferred":
            raise AttachmentError(
                f"Attachment '{entry.get('label') or entry.get('id')}' has not completed transfer."
            )
        stored_path = Path(str(record.get("stored_path") or ""))
        if not stored_path.is_file():
            raise AttachmentError(
                f"Transferred file for attachment '{entry.get('label') or entry.get('id')}' is missing."
            )
        actual_size = stored_path.stat().st_size
        if record.get("size_bytes") is not None and int(record["size_bytes"]) != actual_size:
            registry.mark_processing(record["id"], status="failed", error="Stored file size does not match transferred size.")
            raise AttachmentError("Transferred file size verification failed.")
        if record.get("checksum"):
            verified = await asyncio.to_thread(_sha256_file, stored_path)
            if verified != record["checksum"]:
                registry.mark_processing(record["id"], status="failed", error="Stored file checksum verification failed.")
                raise AttachmentError("Transferred file checksum verification failed.")

        registry.mark_processing(record["id"], status="pending")
        started = time.monotonic()
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    process_attachment_file,
                    stored_path,
                    str(record.get("original_name") or entry.get("label") or stored_path.name),
                    str(record.get("mime_type") or entry.get("mimeType") or ""),
                ),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            result = ProcessingResult(
                status="failed",
                kind="unknown",
                error=f"Content processing timed out after {timeout:g}s.",
            )
        except Exception as exc:
            result = ProcessingResult(
                status="failed",
                kind="unknown",
                error=f"Content processing failed: {type(exc).__name__}: {exc}",
            )
        duration_ms = int((time.monotonic() - started) * 1000)
        extracted_ref = ""
        if result.text:
            extracted_ref = await asyncio.to_thread(
                registry.write_extracted, record["id"], _bounded_text(result.text)
            )
        registry.mark_processing(
            record["id"],
            status=result.status,
            extracted_ref=extracted_ref or None,
            error=result.error,
        )
        updated = registry.get(record["id"]) or record
        block_lines = [
            f"Original filename: {updated.get('original_name')}",
            f"Checksum (SHA-256): {updated.get('checksum') or 'unavailable'}",
            f"Processing status: {result.status}" + (f" ({result.error})" if result.error else ""),
            f"File reference: {record['id']}",
        ]
        if result.metadata:
            try:
                meta_json = json.dumps(result.metadata, ensure_ascii=False, default=str)[:4000]
                block_lines.append(f"Metadata: {meta_json}")
            except Exception:
                pass
        if result.text and result.status in {"ready", "unsupported"}:
            chunks = _chunk_text(result.text)
            block_lines.append(f"Extracted content chunks: {len(chunks)} (chunk size 8000 characters)")
            for index, chunk in enumerate(chunks, start=1):
                candidate = f"--- chunk {index}/{len(chunks)} ---\n{chunk}"
                if len(candidate) > remaining:
                    block_lines.append(
                        f"... [{len(chunks) - index + 1} more chunk(s) available through the extracted content reference; context budget reached] ..."
                    )
                    break
                block_lines.append(candidate)
                remaining -= len(candidate)
        elif result.status == "unsupported":
            block_lines.append(
                "Content extraction is unavailable for this format. The original file is preserved and registered; do not claim to have read its contents."
            )
        elif result.status == "failed":
            block_lines.append(
                "Content extraction failed, but the original file remains transferred and available by reference."
            )
        elif result.status == "ready" and not result.text:
            block_lines.append("Content extraction completed; no readable text was found.")
        block = _format_attachment_block(
            {
                **entry,
                "mimeType": updated.get("mime_type") or entry.get("mimeType"),
                "sizeBytes": updated.get("size_bytes"),
                "transferStatus": updated.get("transfer_status"),
                "processingStatus": result.status,
                "checksum": updated.get("checksum"),
            },
            block_lines,
        )
        if len(block) > remaining:
            # Preserve at least the manifest header even in a tight budget.
            block = _format_attachment_block(
                {
                    **entry,
                    "mimeType": updated.get("mime_type") or entry.get("mimeType"),
                    "sizeBytes": updated.get("size_bytes"),
                    "transferStatus": updated.get("transfer_status"),
                    "processingStatus": result.status,
                    "checksum": updated.get("checksum"),
                },
                block_lines[:4] + ["... [content omitted: context budget reached] ..."],
            )
        context_blocks.append(block)
        remaining = max(0, remaining - len(block))
        if result.image_data_url and supports_vision:
            if len(images) < 8:
                images.append(
                    {
                        "name": str(updated.get("original_name") or "image"),
                        "data_url": result.image_data_url,
                    }
                )
        statuses.append(
            {
                "id": record["id"],
                "type": att_type,
                "label": updated.get("original_name"),
                "sizeBytes": updated.get("size_bytes"),
                "checksum": updated.get("checksum"),
                "transferStatus": updated.get("transfer_status"),
                "processingStatus": result.status,
                "kind": result.kind,
                "durationMs": duration_ms,
                "error": result.error,
                "imageAvailable": bool(result.image_data_url and supports_vision),
            }
        )

    context = ""
    if context_blocks:
        context = (
            "<attachment_context>\n"
            f"The user attached {len(manifest)} resource(s). Each file below was transferred and registered by KRYTH.\n"
            "Use only the extracted content that is actually present. A file with unavailable extraction is still attached by reference; do not claim to have read it.\n\n"
            + "\n\n".join(context_blocks)
            + "\n</attachment_context>"
        )
    return {"context": context, "images": images, "statuses": statuses}
