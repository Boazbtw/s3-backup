from pathlib import Path

from s3_backup.state import SyncStateStore


def test_sqlite_state_upsert_list_and_runs(tmp_path: Path) -> None:
    db_path = tmp_path / "state" / "sync.db"
    store = SyncStateStore(db_path)
    try:
        assert store.get_file("docs/a.pdf") is None
        assert store.count_tracked_files() == (0, 0)

        store.upsert_file(
            rel_path="docs/a.pdf",
            size_bytes=512,
            mtime_ns=1_000_000,
            sha256="a" * 64,
            s3_key="backups/docs/a.pdf",
            etag="etag-1",
            version_id="v1",
        )
        rec = store.get_file("docs/a.pdf")
        assert rec is not None
        assert rec.version_id == "v1"
        assert store.count_tracked_files() == (1, 512)

        # Upsert updates existing row without duplicating
        store.upsert_file(
            rel_path="docs/a.pdf",
            size_bytes=1024,
            mtime_ns=2_000_000,
            sha256="b" * 64,
            s3_key="backups/docs/a.pdf",
            etag="etag-2",
            version_id="v2",
        )
        assert store.count_tracked_files() == (1, 1024)
        files = store.list_files()
        assert len(files) == 1
        assert files[0].sha256 == "b" * 64

        run_id = store.record_run(
            source_dir=tmp_path,
            bucket="my-bucket",
            scanned_count=1,
            uploaded_count=1,
            skipped_count=0,
            bytes_uploaded=1024,
            dry_run=False,
        )
        assert run_id == 1
        runs = store.list_runs()
        assert len(runs) == 1
        assert runs[0].bucket == "my-bucket"
        assert runs[0].dry_run is False
    finally:
        store.close()
