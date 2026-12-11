"""Incremental sync orchestration combining scanner, SHA-256 detection, S3, and SQLite."""

from dataclasses import dataclass
from pathlib import Path

from s3_backup.config import BackupConfig
from s3_backup.hasher import sha256_file
from s3_backup.scanner import ScannedFile, scan_directory
from s3_backup.state import SyncStateStore
from s3_backup.uploader import S3Uploader


@dataclass(slots=True, frozen=True)
class SyncSummary:
    """Outcome counters for a backup sync run."""

    scanned: int
    uploaded: int
    skipped: int
    bytes_uploaded: int
    uploaded_keys: list[str]


class BackupSyncEngine:
    """Coordinates incremental folder-to-S3 backup runs."""

    def __init__(
        self,
        config: BackupConfig,
        state: SyncStateStore,
        uploader: S3Uploader,
    ) -> None:
        self.config = config
        self.state = state
        self.uploader = uploader

    def sync_single_file(self, item: ScannedFile) -> tuple[bool, str]:
        """Check whether ``item`` changed and upload if new or modified.

        Returns ``(was_uploaded, s3_key)``.
        """
        s3_key = f"{self.config.normalized_prefix()}{item.rel_path}"
        prior = self.state.get_file(item.rel_path)

        # Fast-path skip when file size and nanosecond mtime match prior state.
        if (
            not self.config.force_hash
            and prior is not None
            and prior.size_bytes == item.size_bytes
            and prior.mtime_ns == item.mtime_ns
            and prior.s3_key == s3_key
        ):
            return False, s3_key

        digest = sha256_file(item.path)

        # Content-level skip when mtime changed (e.g. touch) but SHA-256 is identical.
        if prior is not None and prior.sha256 == digest and prior.s3_key == s3_key:
            if not self.config.dry_run:
                self.state.upsert_file(
                    rel_path=item.rel_path,
                    size_bytes=item.size_bytes,
                    mtime_ns=item.mtime_ns,
                    sha256=digest,
                    s3_key=s3_key,
                    etag=prior.etag,
                    version_id=prior.version_id,
                )
            return False, s3_key

        if self.config.dry_run:
            return True, s3_key

        result = self.uploader.upload_file(
            local_path=item.path,
            s3_key=s3_key,
            sha256_hex=digest,
            mtime_ns=item.mtime_ns,
        )
        self.state.upsert_file(
            rel_path=item.rel_path,
            size_bytes=item.size_bytes,
            mtime_ns=item.mtime_ns,
            sha256=digest,
            s3_key=result.s3_key,
            etag=result.etag,
            version_id=result.version_id,
        )
        return True, result.s3_key

    def sync_path(self, file_path: Path) -> tuple[bool, str]:
        """Sync a single file path (used by the Watchdog real-time watcher)."""
        root = self.config.source_dir.resolve()
        resolved = file_path.resolve()
        stat = resolved.stat()
        item = ScannedFile(
            path=resolved,
            rel_path=resolved.relative_to(root).as_posix(),
            size_bytes=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
        )
        return self.sync_single_file(item)

    def run_once(self) -> SyncSummary:
        """Scan ``config.source_dir``, upload new/modified files, and log run history."""
        files = scan_directory(self.config.source_dir, self.config.ignore_patterns)
        uploaded_count = 0
        skipped_count = 0
        bytes_uploaded = 0
        uploaded_keys: list[str] = []

        for item in files:
            was_uploaded, s3_key = self.sync_single_file(item)
            if was_uploaded:
                uploaded_count += 1
                bytes_uploaded += item.size_bytes
                uploaded_keys.append(s3_key)
            else:
                skipped_count += 1

        self.state.record_run(
            source_dir=self.config.source_dir,
            bucket=self.config.bucket,
            scanned_count=len(files),
            uploaded_count=uploaded_count,
            skipped_count=skipped_count,
            bytes_uploaded=bytes_uploaded,
            dry_run=self.config.dry_run,
        )
        return SyncSummary(
            scanned=len(files),
            uploaded=uploaded_count,
            skipped=skipped_count,
            bytes_uploaded=bytes_uploaded,
            uploaded_keys=uploaded_keys,
        )
