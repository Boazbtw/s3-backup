import os
from pathlib import Path

import boto3
from click.testing import CliRunner
from moto import mock_aws

from s3_backup.cli import cli
from s3_backup.config import BackupConfig
from s3_backup.state import SyncStateStore
from s3_backup.sync import BackupSyncEngine
from s3_backup.uploader import S3Uploader


def test_incremental_sync_skips_unchanged_and_reuploads_modified(tmp_path: Path) -> None:
    src = tmp_path / "laptop"
    src.mkdir()
    doc = src / "resume.pdf"
    doc.write_bytes(b"version-1")
    db_path = tmp_path / "sync.db"

    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="backup-bucket")
        client.put_bucket_versioning(
            Bucket="backup-bucket",
            VersioningConfiguration={"Status": "Enabled"},
        )

        cfg = BackupConfig(
            source_dir=src, bucket="backup-bucket", prefix="laptop/", db_path=db_path
        )
        state = SyncStateStore(db_path)
        try:
            engine = BackupSyncEngine(
                config=cfg,
                state=state,
                uploader=S3Uploader(bucket="backup-bucket", client=client),
            )

            # 1. Initial sync uploads resume.pdf
            first = engine.run_once()
            assert first.scanned == 1
            assert first.uploaded == 1
            assert first.skipped == 0

            # 2. Second sync skips unchanged file
            second = engine.run_once()
            assert second.uploaded == 0
            assert second.skipped == 1

            # 3. Touch mtime without changing content -> skipped via SHA-256 check
            stat = doc.stat()
            os.utime(doc, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
            touched = engine.run_once()
            assert touched.uploaded == 0
            assert touched.skipped == 1

            # 4. Modify content -> re-uploaded as new S3 object version
            doc.write_bytes(b"version-2-updated")
            modified = engine.run_once()
            assert modified.uploaded == 1
            assert modified.skipped == 0

            versions = client.list_object_versions(
                Bucket="backup-bucket",
                Prefix="laptop/resume.pdf",
            )["Versions"]
            assert len(versions) == 2

            # Direct single-path sync (used by Watchdog handler)
            extra = src / "photo.jpg"
            extra.write_bytes(b"jpg-data")
            uploaded, key = engine.sync_path(extra)
            assert uploaded is True
            assert key == "laptop/photo.jpg"
        finally:
            state.close()


def test_cli_sync_dry_run_status_and_history(tmp_path: Path) -> None:
    src = tmp_path / "docs"
    src.mkdir()
    (src / "notes.txt").write_text("important notes", encoding="utf-8")
    db_path = tmp_path / "history.db"

    runner = CliRunner()

    # Empty history prints helpful message
    empty_hist = runner.invoke(cli, ["history", "--db", str(db_path)])
    assert empty_hist.exit_code == 0
    assert "No synced files recorded yet." in empty_hist.output

    # Missing bucket fails cleanly
    missing = runner.invoke(cli, ["sync", "--source", str(src), "--db", str(db_path)])
    assert missing.exit_code != 0

    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="cli-backup-bucket")
        s3.put_bucket_versioning(
            Bucket="cli-backup-bucket",
            VersioningConfiguration={"Status": "Enabled"},
        )

        dry = runner.invoke(
            cli,
            [
                "sync",
                "--source",
                str(src),
                "--bucket",
                "cli-backup-bucket",
                "--db",
                str(db_path),
                "--dry-run",
            ],
        )
        assert dry.exit_code == 0
        assert "[DRY-RUN]" in dry.output
        assert "Uploaded 1" in dry.output

        real = runner.invoke(
            cli,
            [
                "sync",
                "--source",
                str(src),
                "--bucket",
                "cli-backup-bucket",
                "--db",
                str(db_path),
            ],
        )
        assert real.exit_code == 0
        assert "Uploaded 1" in real.output

        status_res = runner.invoke(cli, ["status", "--db", str(db_path)])
        assert status_res.exit_code == 0
        assert "Tracked files: 1" in status_res.output

        hist_res = runner.invoke(cli, ["history", "--db", str(db_path)])
        assert hist_res.exit_code == 0
        assert "notes.txt" in hist_res.output
