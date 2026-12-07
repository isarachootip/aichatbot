"""Upload filename, size, and magic-byte signature validation for knowledge files."""

import re
from pathlib import Path

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
ALLOWED_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".docx", ".xlsx", ".csv", ".txt"})
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9ก-๙._-]+")
_ZIP_MAGIC = b"PK\x03\x04"
_PDF_MAGIC = b"%PDF-"


class InvalidDocumentError(ValueError):
    """Raised on unsupported extension, oversized file, empty payload, or bad magic bytes."""


def _verify_magic_bytes(ext: str, data: bytes) -> None:
    if ext == ".pdf":
        if not data[:8].lstrip().startswith(_PDF_MAGIC):
            raise InvalidDocumentError("Invalid PDF signature: file content does not match .pdf")
        return
    if ext in {".docx", ".xlsx"}:
        if not data.startswith(_ZIP_MAGIC):
            raise InvalidDocumentError(
                f"Invalid Office archive signature: file content does not match {ext}"
            )
        return
    if ext in {".txt", ".csv"}:
        if b"\x00" in data[:4096]:
            raise InvalidDocumentError(f"Binary content is not allowed for {ext} uploads")
        try:
            data[:8192].decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                data[:8192].decode("cp874")
            except UnicodeDecodeError as exc:
                raise InvalidDocumentError(
                    f"Text encoding for {ext} must be UTF-8 or Thai CP874/TIS-620"
                ) from exc


def validate_document_upload(filename: str, data: bytes) -> str:
    """Validate extension, size, and magic bytes; return a safe object-storage filename."""
    base = Path(filename or "document.txt").name.strip()
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise InvalidDocumentError(
            f"Unsupported format '{ext or 'unknown'}'. Allowed: PDF, DOCX, XLSX, CSV, TXT"
        )
    if not data:
        raise InvalidDocumentError("Uploaded file is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise InvalidDocumentError("Uploaded file exceeds the 20 MB limit")
    _verify_magic_bytes(ext, data)
    return _SAFE_NAME_RE.sub("_", base)[:180] or f"file{ext}"
