from __future__ import annotations

import asyncio
import importlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.core.config import RawObjectStoreKind, Settings
from app.ingestion.hashing import sha256_bytes


@dataclass(frozen=True, slots=True)
class ArchiveWriteResult:
    storage_uri: str
    created: bool


class RawObjectArchive(Protocol):
    async def put_if_absent(self, sha256: str, content: bytes) -> ArchiveWriteResult: ...


class FileRawObjectArchive:
    """Content-addressed, create-only archive suitable for local deployments.

    Production deployments can implement ``RawObjectArchive`` with an immutable S3
    bucket and object-lock/retention configuration without changing ingestion.
    """

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    async def put_if_absent(self, sha256: str, content: bytes) -> ArchiveWriteResult:
        if len(sha256) != 64 or sha256_bytes(content) != sha256:
            raise ValueError("archive key must be the SHA-256 of the exact content")
        return await asyncio.to_thread(self._write, sha256, content)

    def _write(self, sha256: str, content: bytes) -> ArchiveWriteResult:
        target = self._root / sha256[:2] / sha256[2:4] / sha256
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o440)
        except FileExistsError:
            if sha256_bytes(target.read_bytes()) != sha256:
                raise RuntimeError("content-addressed archive object was mutated") from None
            return ArchiveWriteResult(storage_uri=target.as_uri(), created=False)

        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return ArchiveWriteResult(storage_uri=target.as_uri(), created=True)


class S3RawObjectArchive:
    """Create-only S3-compatible archive for production raw source bytes."""

    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None = None,
        region_name: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        prefix: str = "raw",
    ) -> None:
        if not bucket.strip():
            raise ValueError("S3 bucket is required")
        boto3: Any = importlib.import_module("boto3")
        botocore_exceptions: Any = importlib.import_module("botocore.exceptions")
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=region_name,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
        )
        self._client_error: Any = botocore_exceptions.ClientError
        self._bucket = bucket
        self._prefix = prefix.strip("/")

    async def ensure_bucket(self) -> None:
        await asyncio.to_thread(self._ensure_bucket)

    async def put_if_absent(self, sha256: str, content: bytes) -> ArchiveWriteResult:
        if len(sha256) != 64 or sha256_bytes(content) != sha256:
            raise ValueError("archive key must be the SHA-256 of the exact content")
        return await asyncio.to_thread(self._put, sha256, content)

    def _key(self, sha256: str) -> str:
        return "/".join(
            part for part in (self._prefix, sha256[:2], sha256[2:4], sha256) if part
        )

    def _ensure_bucket(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except self._client_error as exc:
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status not in {404, 400}:
                raise
            self._client.create_bucket(Bucket=self._bucket)

    def _put(self, sha256: str, content: bytes) -> ArchiveWriteResult:
        # Local Compose and newly provisioned deployments may start with an empty
        # object-store account.  Make the archive ready at the write boundary so
        # the first ingestion cannot fail merely because no object has been
        # written before.  Existing production buckets only incur a HEAD request.
        self._ensure_bucket()
        key = self._key(sha256)
        existing = self._head(key)
        if existing is not None:
            self._verify_metadata(existing, sha256)
            return ArchiveWriteResult(
                storage_uri=f"s3://{self._bucket}/{key}", created=False
            )
        try:
            self._client.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=content,
                Metadata={"sha256": sha256},
                ContentType="application/octet-stream",
                IfNoneMatch="*",
            )
            created = True
        except self._client_error as exc:
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status not in {409, 412}:
                raise
            existing = self._head(key)
            if existing is None:
                raise RuntimeError(
                    "S3 conditional create failed without an existing object"
                ) from exc
            self._verify_metadata(existing, sha256)
            created = False
        return ArchiveWriteResult(storage_uri=f"s3://{self._bucket}/{key}", created=created)

    def _head(self, key: str) -> dict[str, Any] | None:
        try:
            response: dict[str, Any] = self._client.head_object(
                Bucket=self._bucket,
                Key=key,
            )
        except self._client_error as exc:
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status == 404:
                return None
            raise
        return response

    @staticmethod
    def _verify_metadata(response: dict[str, Any], sha256: str) -> None:
        metadata = response.get("Metadata")
        if not isinstance(metadata, dict) or metadata.get("sha256") != sha256:
            raise RuntimeError("S3 raw object exists without the expected content hash")


def build_raw_object_archive(settings: Settings) -> RawObjectArchive:
    if settings.raw_object_store is RawObjectStoreKind.LOCAL:
        return FileRawObjectArchive(Path(settings.raw_object_local_path))
    return S3RawObjectArchive(
        bucket=settings.s3_bucket,
        endpoint_url=settings.s3_endpoint,
        region_name=settings.s3_region,
        access_key_id=(
            settings.s3_access_key.get_secret_value() if settings.s3_access_key else None
        ),
        secret_access_key=(
            settings.s3_secret_key.get_secret_value() if settings.s3_secret_key else None
        ),
    )
