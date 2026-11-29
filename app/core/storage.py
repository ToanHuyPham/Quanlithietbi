from __future__ import annotations

import os
import uuid
from abc import ABC, abstractmethod
from pathlib import Path

from app.core.config import get_settings
from app.core.exceptions import AppException, ErrorCode

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf", ".doc", ".docx"}
ALLOWED_CONTENT_TYPES = {
    "image/jpeg",
    "image/png",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

_MAGIC_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".pdf": (b"%PDF-",),
    ".doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    ".docx": (b"PK\x03\x04",),
}


def validate_upload_file(
    filename: str | None,
    content_type: str | None,
    data: bytes,
    max_bytes: int | None = None,
) -> tuple[str, str]:
    settings = get_settings()
    limit = max_bytes if max_bytes is not None else settings.MAX_UPLOAD_SIZE_BYTES

    if not data:
        raise AppException(400, ErrorCode.VALIDATION_ERROR, "Uploaded file is empty")
    if len(data) > limit:
        raise AppException(
            413,
            ErrorCode.PAYLOAD_TOO_LARGE,
            f"File size exceeds maximum limit of {limit} bytes",
        )

    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise AppException(
            415,
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported file extension '{ext}'. Allowed: JPG, PNG, PDF, DOC, DOCX",
        )

    if content_type and content_type not in ALLOWED_CONTENT_TYPES:
        raise AppException(
            415,
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported content-type '{content_type}'",
        )

    signatures = _MAGIC_SIGNATURES.get(ext, ())
    if signatures and not any(data.startswith(sig) for sig in signatures):
        raise AppException(
            415,
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            "File content does not match its extension",
        )

    return ext, content_type or "application/octet-stream"


class StorageBackend(ABC):
    @abstractmethod
    def save(self, data: bytes, ext: str, subdir: str = "handovers") -> tuple[str, str]:
        """Saves file bytes and returns (stored_filename, storage_path)."""

    @abstractmethod
    def resolve_path(self, storage_path: str) -> Path:
        """Resolves a stored path safely for reading."""

    @abstractmethod
    def delete(self, storage_path: str) -> None:
        """Deletes a stored file if it exists (best-effort cleanup)."""


class LocalFileStorage(StorageBackend):
    def __init__(self, base_dir: str | None = None) -> None:
        self.base_dir = Path(base_dir or get_settings().STORAGE_LOCAL_DIR).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save(self, data: bytes, ext: str, subdir: str = "handovers") -> tuple[str, str]:
        target_dir = (self.base_dir / subdir).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        stored_filename = f"{uuid.uuid4().hex}{ext}"
        full_path = (target_dir / stored_filename).resolve()
        if not str(full_path).startswith(str(self.base_dir)):
            raise AppException(400, ErrorCode.VALIDATION_ERROR, "Invalid storage path")

        with open(full_path, "wb") as f:
            f.write(data)

        rel_path = f"{subdir}/{stored_filename}"
        return stored_filename, rel_path

    def resolve_path(self, storage_path: str) -> Path:
        full_path = (self.base_dir / storage_path).resolve()
        if not str(full_path).startswith(str(self.base_dir)) or not full_path.is_file():
            raise AppException(404, ErrorCode.NOT_FOUND, "Attachment file not found")
        return full_path

    def delete(self, storage_path: str) -> None:
        try:
            full_path = (self.base_dir / storage_path).resolve()
            if str(full_path).startswith(str(self.base_dir)) and full_path.is_file():
                os.remove(full_path)
        except OSError:
            pass


def get_storage() -> StorageBackend:
    return LocalFileStorage()
