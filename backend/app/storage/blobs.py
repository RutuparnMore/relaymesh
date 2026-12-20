"""Object storage abstraction for ticket resolution proof artifacts.

Supports AWS S3 / MinIO with pre-signed URLs and a signed local-filesystem fallback
for development environments where MinIO/S3 is unavailable.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from fastapi import HTTPException, status

from app.config import Settings
from app.security import sign_local_file_key, verify_local_file_signature

logger = logging.getLogger(__name__)

# Strictly allowlisted extensions & MIME types (excludes SVG/HTML/JS to prevent stored XSS)
ALLOWED_EXTENSIONS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".log": "text/plain",
    ".md": "text/markdown",
    ".json": "application/json",
    ".csv": "text/csv",
    ".diff": "text/plain",
    ".patch": "text/plain",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}

INLINE_SAFE_MIME_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "application/pdf",
    "text/plain",
    "video/mp4",
    "video/webm",
}

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


@dataclass(frozen=True)
class StoredObject:
    key: str
    filename: str
    content_type: str
    size_bytes: int


def sanitize_and_validate_upload(
    filename: str,
    declared_content_type: str | None,
    size_bytes: int,
    max_upload_bytes: int,
) -> tuple[str, str]:
    clean_name = Path(filename or "artifact.txt").name
    clean_name = _SAFE_NAME_RE.sub("_", clean_name).strip("._") or "artifact.txt"
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported proof file type '{ext}'. Allowed: {allowed}",
        )
    if size_bytes <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded proof file is empty.",
        )
    if size_bytes > max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Proof file exceeds maximum size of {max_upload_bytes // (1024 * 1024)} MB.",
        )
    content_type = ALLOWED_EXTENSIONS[ext]
    if declared_content_type and declared_content_type in {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "application/pdf",
        "text/plain",
        "application/json",
        "text/csv",
        "video/mp4",
        "video/webm",
    }:
        content_type = declared_content_type
    return clean_name[:120], content_type


class BlobStore(ABC):
    mode: str

    @abstractmethod
    async def put_proof(
        self,
        *,
        ticket_id: str,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> StoredObject: ...

    @abstractmethod
    async def generate_download_url(self, object_key: str, filename: str | None = None) -> str: ...

    @abstractmethod
    async def read_local_object(self, object_key: str, signature: str) -> tuple[bytes, str]: ...


class S3BlobStore(BlobStore):
    mode = "s3"

    def __init__(self, settings: Settings) -> None:
        import boto3
        from botocore.config import Config

        self._bucket = settings.s3_bucket
        self._expire_seconds = settings.s3_presign_expire_seconds
        config_kwargs: dict = {
            "signature_version": "s3v4",
            "connect_timeout": 3,
            "read_timeout": 10,
        }
        if settings.s3_endpoint_url:
            # Required for Supabase Storage S3 and MinIO path-style endpoints.
            config_kwargs["s3"] = {"addressing_style": "path"}
        client_kwargs = {
            "service_name": "s3",
            "region_name": settings.s3_region,
            "aws_access_key_id": settings.s3_access_key,
            "aws_secret_access_key": settings.s3_secret_key,
            "config": Config(**config_kwargs),
        }
        if settings.s3_endpoint_url:
            client_kwargs["endpoint_url"] = settings.s3_endpoint_url
        self._client = boto3.client(**client_kwargs)

        public_kwargs = dict(client_kwargs)
        if settings.s3_public_endpoint_url:
            public_kwargs["endpoint_url"] = settings.s3_public_endpoint_url
        self._presign_client = (
            boto3.client(**public_kwargs)
            if settings.s3_public_endpoint_url and settings.s3_public_endpoint_url != settings.s3_endpoint_url
            else self._client
        )

    async def ensure_bucket(self) -> None:
        def _ensure() -> None:
            from botocore.exceptions import ClientError

            try:
                self._client.head_bucket(Bucket=self._bucket)
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code in {"404", "NoSuchBucket", "NotFound"}:
                    self._client.create_bucket(Bucket=self._bucket)
                elif code in {"403", "AccessDenied"}:
                    # Scoped Cloudflare R2 / AWS IAM tokens often omit HeadBucket/CreateBucket
                    # while granting PutObject/GetObject on an already-created bucket.
                    logger.warning(
                        "Skipping bucket check for '%s' (HTTP 403/AccessDenied); assuming bucket exists.",
                        self._bucket,
                    )
                else:
                    raise

        await asyncio.to_thread(_ensure)
        logger.info("S3/R2 blob store ready (bucket=%s).", self._bucket)

    async def put_proof(
        self,
        *,
        ticket_id: str,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> StoredObject:
        ext = Path(filename).suffix.lower()
        key = f"tickets/{ticket_id}/{uuid.uuid4().hex}{ext}"

        def _upload() -> None:
            self._client.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
                Metadata={"original_filename": filename},
            )

        await asyncio.to_thread(_upload)
        return StoredObject(key=key, filename=filename, content_type=content_type, size_bytes=len(data))

    async def generate_download_url(self, object_key: str, filename: str | None = None) -> str:
        params: dict[str, str] = {"Bucket": self._bucket, "Key": object_key}
        if filename:
            ext = Path(filename).suffix.lower()
            mime = ALLOWED_EXTENSIONS.get(ext, "application/octet-stream")
            disposition = "inline" if mime in INLINE_SAFE_MIME_TYPES else "attachment"
            params["ResponseContentDisposition"] = f'{disposition}; filename="{filename}"'
        return await asyncio.to_thread(
            self._presign_client.generate_presigned_url,
            "get_object",
            Params=params,
            ExpiresIn=self._expire_seconds,
        )

    async def read_local_object(self, object_key: str, signature: str) -> tuple[bytes, str]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Local file endpoint is disabled when S3/MinIO is active.",
        )


class LocalBlobStore(BlobStore):
    mode = "local"

    def __init__(self, settings: Settings) -> None:
        self._root = settings.local_storage_dir.resolve()
        self._root.mkdir(parents=True, exist_ok=True)
        self._secret = settings.local_file_signing_secret
        self._expire_seconds = settings.s3_presign_expire_seconds
        logger.info("Blob store initialized in local filesystem mode (%s).", self._root)

    def _safe_path(self, object_key: str) -> Path:
        if not object_key or ".." in object_key or object_key.startswith("/") or "\\" in object_key:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid object key.")
        target = (self._root / object_key).resolve()
        if not target.is_relative_to(self._root):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid object path.")
        return target

    async def put_proof(
        self,
        *,
        ticket_id: str,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> StoredObject:
        safe_ticket = _SAFE_NAME_RE.sub("", ticket_id) or "ticket"
        ext = Path(filename).suffix.lower()
        key = f"tickets/{safe_ticket}/{uuid.uuid4().hex}{ext}"
        target = self._safe_path(key)

        def _write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        await asyncio.to_thread(_write)
        return StoredObject(key=key, filename=filename, content_type=content_type, size_bytes=len(data))

    async def generate_download_url(self, object_key: str, filename: str | None = None) -> str:
        sig = sign_local_file_key(object_key, self._expire_seconds, self._secret)
        name_q = f"&name={quote(filename)}" if filename else ""
        return f"/api/files/proof?key={quote(object_key)}&sig={quote(sig)}{name_q}"

    async def read_local_object(self, object_key: str, signature: str) -> tuple[bytes, str]:
        if not verify_local_file_signature(object_key, signature, self._secret):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid or expired proof asset signature.",
            )
        target = self._safe_path(object_key)
        if not target.exists():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proof asset not found.")
        ext = target.suffix.lower()
        mime = ALLOWED_EXTENSIONS.get(ext, "application/octet-stream")
        data = await asyncio.to_thread(target.read_bytes)
        return data, mime
