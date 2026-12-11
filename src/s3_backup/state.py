"""SQLite sync history store tracking uploaded file digests, ETags, and S3 versions."""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(slots=True, frozen=True)
class SyncedFileRecord:
    """Persisted sync state for a single relative file path."""

    rel_path: str
    size_bytes: int
    mtime_ns: int
    sha256: str
    s3_key: str
    etag: str
    version_id: str | None
    last_synced_at: str


@dataclass(slots=True, frozen=True)
class SyncRunRecord:
    """Summary row for a completed backup/sync execution."""

    run_id: int
    started_at: str
    source_dir: str
    bucket: str
    scanned_count: int
    uploaded_count: int
    skipped_count: int
    bytes_uploaded: int
    dry_run: bool


class SyncStateStore:
    """SQLite persistence for incremental file sync history and audit logs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        if str(db_path) != ":memory:":
            db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS synced_files (
                    rel_path TEXT PRIMARY KEY,
                    size_bytes INTEGER NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    s3_key TEXT NOT NULL,
                    etag TEXT NOT NULL,
                    version_id TEXT,
                    last_synced_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sync_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    source_dir TEXT NOT NULL,
                    bucket TEXT NOT NULL,
                    scanned_count INTEGER NOT NULL,
                    uploaded_count INTEGER NOT NULL,
                    skipped_count INTEGER NOT NULL,
                    bytes_uploaded INTEGER NOT NULL,
                    dry_run INTEGER NOT NULL
                )
                """
            )

    def get_file(self, rel_path: str) -> SyncedFileRecord | None:
        """Look up the last synced metadata for ``rel_path``."""
        row = self._conn.execute(
            "SELECT * FROM synced_files WHERE rel_path = ?",
            (rel_path,),
        ).fetchone()
        if row is None:
            return None
        return SyncedFileRecord(
            rel_path=str(row["rel_path"]),
            size_bytes=int(row["size_bytes"]),
            mtime_ns=int(row["mtime_ns"]),
            sha256=str(row["sha256"]),
            s3_key=str(row["s3_key"]),
            etag=str(row["etag"]),
            version_id=str(row["version_id"]) if row["version_id"] is not None else None,
            last_synced_at=str(row["last_synced_at"]),
        )

    def upsert_file(
        self,
        rel_path: str,
        size_bytes: int,
        mtime_ns: int,
        sha256: str,
        s3_key: str,
        etag: str,
        version_id: str | None,
    ) -> None:
        """Insert or update sync metadata after a successful S3 upload."""
        now_iso = datetime.now(UTC).isoformat()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO synced_files (
                    rel_path, size_bytes, mtime_ns, sha256, s3_key, etag, version_id, last_synced_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    size_bytes = excluded.size_bytes,
                    mtime_ns = excluded.mtime_ns,
                    sha256 = excluded.sha256,
                    s3_key = excluded.s3_key,
                    etag = excluded.etag,
                    version_id = excluded.version_id,
                    last_synced_at = excluded.last_synced_at
                """,
                (rel_path, size_bytes, mtime_ns, sha256, s3_key, etag, version_id, now_iso),
            )

    def record_run(
        self,
        source_dir: Path,
        bucket: str,
        scanned_count: int,
        uploaded_count: int,
        skipped_count: int,
        bytes_uploaded: int,
        dry_run: bool,
    ) -> int:
        """Persist an audit summary row for a sync run and return its ID."""
        started_at = datetime.now(UTC).isoformat()
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO sync_runs (
                    started_at, source_dir, bucket, scanned_count,
                    uploaded_count, skipped_count, bytes_uploaded, dry_run
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    started_at,
                    str(source_dir),
                    bucket,
                    scanned_count,
                    uploaded_count,
                    skipped_count,
                    bytes_uploaded,
                    int(dry_run),
                ),
            )
        assert cursor.lastrowid is not None
        return int(cursor.lastrowid)

    def list_files(self, limit: int = 100) -> list[SyncedFileRecord]:
        """Return recently synced files ordered by most recent sync."""
        rows = self._conn.execute(
            "SELECT * FROM synced_files ORDER BY last_synced_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            SyncedFileRecord(
                rel_path=str(r["rel_path"]),
                size_bytes=int(r["size_bytes"]),
                mtime_ns=int(r["mtime_ns"]),
                sha256=str(r["sha256"]),
                s3_key=str(r["s3_key"]),
                etag=str(r["etag"]),
                version_id=str(r["version_id"]) if r["version_id"] is not None else None,
                last_synced_at=str(r["last_synced_at"]),
            )
            for r in rows
        ]

    def list_runs(self, limit: int = 20) -> list[SyncRunRecord]:
        """Return recent sync runs newest-first."""
        rows = self._conn.execute(
            "SELECT * FROM sync_runs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            SyncRunRecord(
                run_id=int(r["id"]),
                started_at=str(r["started_at"]),
                source_dir=str(r["source_dir"]),
                bucket=str(r["bucket"]),
                scanned_count=int(r["scanned_count"]),
                uploaded_count=int(r["uploaded_count"]),
                skipped_count=int(r["skipped_count"]),
                bytes_uploaded=int(r["bytes_uploaded"]),
                dry_run=bool(r["dry_run"]),
            )
            for r in rows
        ]

    def count_tracked_files(self) -> tuple[int, int]:
        """Return (total_files, total_bytes) currently tracked in SQLite."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(size_bytes), 0) AS total_bytes FROM synced_files"
        ).fetchone()
        assert row is not None
        return int(row["cnt"]), int(row["total_bytes"])

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()
