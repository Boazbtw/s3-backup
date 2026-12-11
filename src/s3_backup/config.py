"""Configuration loaded from CLI flags and environment variables."""

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_IGNORE_PATTERNS: tuple[str, ...] = (
    ".DS_Store",
    "Thumbs.db",
    "desktop.ini",
    "*.tmp",
    "*.part",
    ".git/*",
    "__pycache__/*",
)


@dataclass(slots=True, frozen=True)
class BackupConfig:
    """Runtime settings for scanning and uploading files to Amazon S3."""

    source_dir: Path
    bucket: str
    prefix: str = "backups/"
    region: str = "us-east-1"
    storage_class: str = "STANDARD_IA"
    db_path: Path = field(default_factory=lambda: Path("./sync_history.db"))
    ignore_patterns: tuple[str, ...] = DEFAULT_IGNORE_PATTERNS
    dry_run: bool = False
    force_hash: bool = False

    def normalized_prefix(self) -> str:
        """Return prefix stripped of leading slashes and ending with '/' if non-empty."""
        cleaned = self.prefix.strip("/")
        return f"{cleaned}/" if cleaned else ""

    @classmethod
    def from_env(
        cls,
        source_dir: Path,
        bucket: str | None = None,
        prefix: str | None = None,
        region: str | None = None,
        storage_class: str | None = None,
        db_path: Path | None = None,
        dry_run: bool = False,
        force_hash: bool = False,
    ) -> "BackupConfig":
        """Build BackupConfig using explicit arguments with environment fallbacks."""
        resolved_bucket = bucket or os.environ.get("S3_BACKUP_BUCKET", "")
        if not resolved_bucket:
            raise ValueError("S3 bucket is required (--bucket or S3_BACKUP_BUCKET)")

        return cls(
            source_dir=source_dir.resolve(),
            bucket=resolved_bucket,
            prefix=prefix if prefix is not None else os.environ.get("S3_BACKUP_PREFIX", "backups/"),
            region=region if region is not None else os.environ.get("AWS_REGION", "us-east-1"),
            storage_class=(
                storage_class
                if storage_class is not None
                else os.environ.get("S3_STORAGE_CLASS", "STANDARD_IA")
            ),
            db_path=(
                db_path
                if db_path is not None
                else Path(os.environ.get("SYNC_DB_PATH", "./sync_history.db"))
            ),
            dry_run=dry_run,
            force_hash=force_hash,
        )
