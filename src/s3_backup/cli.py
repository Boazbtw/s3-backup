"""Command-line interface for s3-backup."""

import time
from pathlib import Path

import click

from s3_backup.config import BackupConfig
from s3_backup.scanner import BackupWatchHandler, start_observer
from s3_backup.state import SyncStateStore
from s3_backup.sync import BackupSyncEngine
from s3_backup.uploader import S3Uploader


@click.group()
def cli() -> None:
    """Personal Cloud Backup & Incremental Amazon S3 File Sync CLI."""


@cli.command()
@click.option(
    "--source",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Local folder to scan and back up.",
)
@click.option("--bucket", default=None, help="Target S3 bucket (or S3_BACKUP_BUCKET).")
@click.option("--prefix", default=None, help="S3 key prefix (default: backups/).")
@click.option("--region", default=None, help="AWS region (default: us-east-1).")
@click.option("--storage-class", default=None, help="S3 storage class (default: STANDARD_IA).")
@click.option(
    "--db",
    "db_path",
    default=None,
    type=click.Path(dir_okay=False, path_type=Path),
    help="SQLite sync history path.",
)
@click.option("--dry-run", is_flag=True, help="Report files that would upload without uploading.")
@click.option("--force-hash", is_flag=True, help="Recompute SHA-256 even if mtime/size match.")
def sync(
    source: Path,
    bucket: str | None,
    prefix: str | None,
    region: str | None,
    storage_class: str | None,
    db_path: Path | None,
    dry_run: bool,
    force_hash: bool,
) -> None:
    """Scan a folder and upload newly added or modified files to Amazon S3."""
    try:
        config = BackupConfig.from_env(
            source_dir=source,
            bucket=bucket,
            prefix=prefix,
            region=region,
            storage_class=storage_class,
            db_path=db_path,
            dry_run=dry_run,
            force_hash=force_hash,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    state = SyncStateStore(config.db_path)
    try:
        uploader = S3Uploader(
            bucket=config.bucket,
            region_name=config.region,
            storage_class=config.storage_class,
        )
        engine = BackupSyncEngine(config=config, state=state, uploader=uploader)
        summary = engine.run_once()
        mode = "[DRY-RUN] " if config.dry_run else ""
        click.echo(
            f"{mode}Scanned {summary.scanned} files | "
            f"Uploaded {summary.uploaded} ({summary.bytes_uploaded} bytes) | "
            f"Skipped {summary.skipped}"
        )
        for key in summary.uploaded_keys:
            click.echo(f"  -> s3://{config.bucket}/{key}")
    finally:
        state.close()


@cli.command()
@click.option(
    "--source",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Local folder to watch continuously.",
)
@click.option("--bucket", default=None, help="Target S3 bucket (or S3_BACKUP_BUCKET).")
@click.option("--prefix", default=None, help="S3 key prefix (default: backups/).")
@click.option("--region", default=None, help="AWS region (default: us-east-1).")
@click.option("--storage-class", default=None, help="S3 storage class (default: STANDARD_IA).")
@click.option(
    "--db",
    "db_path",
    default=None,
    type=click.Path(dir_okay=False, path_type=Path),
    help="SQLite sync history path.",
)
def watch(
    source: Path,
    bucket: str | None,
    prefix: str | None,
    region: str | None,
    storage_class: str | None,
    db_path: Path | None,
) -> None:
    """Perform an initial sync and watch for new/modified files in real time."""
    try:
        config = BackupConfig.from_env(
            source_dir=source,
            bucket=bucket,
            prefix=prefix,
            region=region,
            storage_class=storage_class,
            db_path=db_path,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    state = SyncStateStore(config.db_path)
    uploader = S3Uploader(
        bucket=config.bucket,
        region_name=config.region,
        storage_class=config.storage_class,
    )
    engine = BackupSyncEngine(config=config, state=state, uploader=uploader)
    initial = engine.run_once()
    click.echo(
        f"Initial sync complete: uploaded {initial.uploaded}, skipped {initial.skipped}. "
        f"Watching {config.source_dir}..."
    )

    def _on_change(changed_path: Path) -> None:
        uploaded, s3_key = engine.sync_path(changed_path)
        if uploaded:
            click.echo(f"Synced change -> s3://{config.bucket}/{s3_key}")

    handler = BackupWatchHandler(
        source_dir=config.source_dir,
        on_change=_on_change,
        ignore_patterns=config.ignore_patterns,
    )
    observer = start_observer(config.source_dir, handler)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        click.echo("Stopping watcher...")
    finally:
        observer.stop()
        observer.join()
        state.close()


@cli.command()
@click.option(
    "--db",
    "db_path",
    default=Path("./sync_history.db"),
    type=click.Path(dir_okay=False, path_type=Path),
    help="SQLite sync history path.",
)
def status(db_path: Path) -> None:
    """Show tracked file counts and recent backup runs."""
    state = SyncStateStore(db_path)
    try:
        total_files, total_bytes = state.count_tracked_files()
        click.echo(f"Tracked files: {total_files} ({total_bytes} bytes)")
        runs = state.list_runs(limit=5)
        for run in runs:
            tag = " [dry-run]" if run.dry_run else ""
            click.echo(
                f"  Run #{run.run_id}{tag} @ {run.started_at}: "
                f"scanned={run.scanned_count}, uploaded={run.uploaded_count}, "
                f"skipped={run.skipped_count}, bucket={run.bucket}"
            )
    finally:
        state.close()


@cli.command()
@click.option(
    "--db",
    "db_path",
    default=Path("./sync_history.db"),
    type=click.Path(dir_okay=False, path_type=Path),
    help="SQLite sync history path.",
)
@click.option("--limit", default=20, show_default=True, type=int)
def history(db_path: Path, limit: int) -> None:
    """List recently backed-up files with SHA-256 digests and S3 version IDs."""
    state = SyncStateStore(db_path)
    try:
        records = state.list_files(limit=limit)
        if not records:
            click.echo("No synced files recorded yet.")
            return
        for rec in records:
            ver = rec.version_id or "-"
            click.echo(
                f"{rec.rel_path} | {rec.size_bytes}B | sha256={rec.sha256[:12]}... | "
                f"version={ver} | {rec.last_synced_at}"
            )
    finally:
        state.close()
