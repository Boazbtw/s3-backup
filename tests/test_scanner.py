from pathlib import Path

import pytest
from watchdog.events import FileCreatedEvent, FileModifiedEvent, FileMovedEvent

from s3_backup.scanner import BackupWatchHandler, scan_directory


def test_scan_directory_filters_ignored_files(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "photos").mkdir()
    (tmp_path / "photos" / "pic.jpg").write_bytes(b"jpg-bytes")
    (tmp_path / ".DS_Store").write_bytes(b"junk")
    (tmp_path / "draft.tmp").write_text("temp", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("git", encoding="utf-8")

    items = scan_directory(tmp_path)
    assert [item.rel_path for item in items] == ["notes.txt", "photos/pic.jpg"]


def test_scan_missing_directory_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        scan_directory(tmp_path / "missing")


def test_watch_handler_filters_and_emits_changes(tmp_path: Path) -> None:
    seen: list[Path] = []
    handler = BackupWatchHandler(source_dir=tmp_path, on_change=seen.append)

    good = tmp_path / "report.pdf"
    good.write_bytes(b"%PDF-1.4")
    ignored = tmp_path / "temp.tmp"
    ignored.write_text("ignore", encoding="utf-8")

    handler.on_created(FileCreatedEvent(str(good)))
    handler.on_modified(FileModifiedEvent(str(ignored)))
    handler.on_moved(FileMovedEvent(str(ignored), str(good)))

    assert seen == [good.resolve(), good.resolve()]
