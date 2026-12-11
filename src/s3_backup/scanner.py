"""Pathlib file scanner and Watchdog real-time filesystem watcher."""

from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from s3_backup.config import DEFAULT_IGNORE_PATTERNS


@dataclass(slots=True, frozen=True)
class ScannedFile:
    """Discovered local file with POSIX relative path and stat metadata."""

    path: Path
    rel_path: str
    size_bytes: int
    mtime_ns: int


def should_ignore(rel_path: str, ignore_patterns: tuple[str, ...]) -> bool:
    """Return True if ``rel_path`` or its filename matches any ignore glob."""
    filename = rel_path.rsplit("/", 1)[-1]
    for pattern in ignore_patterns:
        if fnmatch(rel_path, pattern) or fnmatch(filename, pattern):
            return True
    return False


def scan_directory(
    source_dir: Path,
    ignore_patterns: tuple[str, ...] = DEFAULT_IGNORE_PATTERNS,
) -> list[ScannedFile]:
    """Recursively scan ``source_dir`` and return sorted non-ignored files."""
    root = source_dir.resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Source directory does not exist: {root}")

    discovered: list[ScannedFile] = []
    for candidate in root.rglob("*"):
        if not candidate.is_file():
            continue
        rel_path = candidate.relative_to(root).as_posix()
        if should_ignore(rel_path, ignore_patterns):
            continue
        stat = candidate.stat()
        discovered.append(
            ScannedFile(
                path=candidate,
                rel_path=rel_path,
                size_bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
            )
        )
    discovered.sort(key=lambda item: item.rel_path)
    return discovered


class BackupWatchHandler(FileSystemEventHandler):
    """Watchdog handler invoking a callback when local files are created or modified."""

    def __init__(
        self,
        source_dir: Path,
        on_change: Callable[[Path], None],
        ignore_patterns: tuple[str, ...] = DEFAULT_IGNORE_PATTERNS,
    ) -> None:
        super().__init__()
        self._root = source_dir.resolve()
        self._on_change = on_change
        self._ignore_patterns = ignore_patterns

    def _handle_path(self, raw_path: str | bytes) -> None:
        path_str = raw_path.decode("utf-8") if isinstance(raw_path, bytes) else raw_path
        path = Path(path_str).resolve()
        if not path.is_file():
            return
        try:
            rel_path = path.relative_to(self._root).as_posix()
        except ValueError:
            return
        if should_ignore(rel_path, self._ignore_patterns):
            return
        self._on_change(path)

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._handle_path(event.src_path)

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._handle_path(event.src_path)

    def on_moved(self, event: FileSystemEvent) -> None:
        dest_path = getattr(event, "dest_path", None)
        if not event.is_directory and dest_path:
            self._handle_path(dest_path)


def start_observer(
    source_dir: Path,
    handler: FileSystemEventHandler,
) -> Any:
    """Create and start a recursive Watchdog observer for ``source_dir``."""
    observer = Observer()
    observer.schedule(handler, str(source_dir.resolve()), recursive=True)
    observer.start()
    return observer
