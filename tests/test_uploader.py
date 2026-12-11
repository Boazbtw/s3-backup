from pathlib import Path

import boto3
from moto import mock_aws

from s3_backup.uploader import S3Uploader


def test_s3_uploader_writes_object_with_versioning_and_sha256_metadata(tmp_path: Path) -> None:
    sample = tmp_path / "photo.png"
    sample.write_bytes(b"\x89PNG\r\n\x1a\n")

    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="personal-backups")
        client.put_bucket_versioning(
            Bucket="personal-backups",
            VersioningConfiguration={"Status": "Enabled"},
        )

        uploader = S3Uploader(bucket="personal-backups", storage_class="STANDARD_IA", client=client)
        result = uploader.upload_file(
            local_path=sample,
            s3_key="laptop-backups/photo.png",
            sha256_hex="abc123",
            mtime_ns=999,
        )

        assert result.s3_key == "laptop-backups/photo.png"
        assert result.etag
        assert result.version_id is not None

        head = client.head_object(Bucket="personal-backups", Key="laptop-backups/photo.png")
        assert head["Metadata"]["sha256"] == "abc123"
        assert head["Metadata"]["source-mtime-ns"] == "999"
        assert head["ContentType"] == "image/png"
        assert head["ServerSideEncryption"] == "AES256"
