"""Boto3 S3 upload engine with MIME detection, server-side encryption, and SHA-256 metadata."""

import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import boto3


@dataclass(slots=True, frozen=True)
class UploadResult:
    """Metadata returned by Amazon S3 after an object upload."""

    s3_key: str
    etag: str
    version_id: str | None


class S3Uploader:
    """Uploads files to a private Amazon S3 bucket with integrity metadata."""

    def __init__(
        self,
        bucket: str,
        region_name: str = "us-east-1",
        storage_class: str = "STANDARD_IA",
        client: Any | None = None,
    ) -> None:
        self.bucket = bucket
        self.storage_class = storage_class
        self._client: Any = (
            client if client is not None else boto3.client("s3", region_name=region_name)
        )

    def upload_file(
        self,
        local_path: Path,
        s3_key: str,
        sha256_hex: str,
        mtime_ns: int,
    ) -> UploadResult:
        """Upload ``local_path`` to ``s3_key`` with SSE-S3 and SHA-256 user metadata."""
        content_type, _ = mimetypes.guess_type(str(local_path))
        resolved_type = content_type or "application/octet-stream"

        with local_path.open("rb") as body:
            response = self._client.put_object(
                Bucket=self.bucket,
                Key=s3_key,
                Body=body,
                ContentType=resolved_type,
                StorageClass=self.storage_class,
                ServerSideEncryption="AES256",
                Metadata={
                    "sha256": sha256_hex,
                    "source-mtime-ns": str(mtime_ns),
                },
            )

        raw_etag = str(response.get("ETag", "")).strip('"')
        version_id = response.get("VersionId")
        return UploadResult(
            s3_key=s3_key,
            etag=raw_etag,
            version_id=str(version_id) if version_id is not None else None,
        )
