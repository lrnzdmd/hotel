from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import UploadFile

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".md", ".markdown"}

_BINARY_SIGNATURES = (
    b"%PDF-",
    b"PK\x03\x04",
    b"\x7fELF",
    b"MZ",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
)


class FileValidationError(ValueError):
    """Raised when an uploaded file fails extension, magic-byte, or size validation."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class StoredFile:
    storage_path: str
    content_type: str
    extension: str
    sha256: str
    size_bytes: int
    safe_filename: str


def sanitize_filename(original_name: str | None) -> str:
    base = Path(original_name or "document").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned[:180] or "document"


def detect_and_validate_bytes(
    data: bytes,
    *,
    filename: str | None,
    max_bytes: int,
) -> tuple[str, str]:
    """Validate uploaded bytes via magic bytes (never trusting client Content-Type).

    Returns `(canonical_extension, canonical_content_type)`.
    """
    if len(data) == 0:
        raise FileValidationError("Empty files are not allowed")
    if len(data) > max_bytes:
        raise FileValidationError(
            f"File exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB",
            status_code=413,
        )

    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise FileValidationError("Unsupported file type. Allowed formats: PDF, DOCX, Markdown.")

    if ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise FileValidationError("Invalid PDF file signature (magic bytes mismatch)")
        return ".pdf", "application/pdf"

    if ext == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise FileValidationError("Invalid DOCX file signature (magic bytes mismatch)")
        _validate_docx_archive(data, max_uncompressed_bytes=max_bytes * 5)
        return (
            ".docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

    # Markdown (.md / .markdown)
    if b"\x00" in data or any(data.startswith(sig) for sig in _BINARY_SIGNATURES):
        raise FileValidationError("Invalid Markdown file: binary content detected")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FileValidationError("Invalid Markdown file: must be valid UTF-8 text") from exc
    return ".md", "text/markdown; charset=utf-8"


def _validate_docx_archive(data: bytes, *, max_uncompressed_bytes: int) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "word/document.xml" not in names:
                raise FileValidationError("Invalid DOCX archive: missing word/document.xml")
            total_uncompressed = sum(info.file_size for info in zf.infolist())
            if total_uncompressed > max_uncompressed_bytes:
                raise FileValidationError(
                    "DOCX archive exceeds safe decompression limit",
                    status_code=413,
                )
    except zipfile.BadZipFile as exc:
        raise FileValidationError("Corrupted DOCX archive") from exc


class LocalFileStorage:
    """Stores uploaded documents outside static routes using random UUID filenames."""

    def __init__(self, root_dir: str | Path) -> None:
        self._root = Path(root_dir).resolve()

    async def save_upload(
        self,
        upload: UploadFile,
        *,
        property_id: UUID,
        max_bytes: int,
    ) -> StoredFile:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = await upload.read(65_536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise FileValidationError(
                    f"File exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB",
                    status_code=413,
                )
            chunks.append(chunk)

        data = b"".join(chunks)
        ext, content_type = detect_and_validate_bytes(
            data,
            filename=upload.filename,
            max_bytes=max_bytes,
        )
        sha256 = hashlib.sha256(data).hexdigest()

        rel_path = Path(str(property_id)) / f"{uuid4()}{ext}"
        abs_path = self.resolve_path(str(rel_path))
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_bytes(data)

        return StoredFile(
            storage_path=str(rel_path),
            content_type=content_type,
            extension=ext,
            sha256=sha256,
            size_bytes=len(data),
            safe_filename=sanitize_filename(upload.filename),
        )

    def resolve_path(self, storage_path: str) -> Path:
        candidate = (self._root / storage_path).resolve()
        if self._root not in candidate.parents:
            raise FileValidationError("Invalid storage path")
        return candidate

    def read_bytes(self, storage_path: str) -> bytes:
        return self.resolve_path(storage_path).read_bytes()
