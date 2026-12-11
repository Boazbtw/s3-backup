"""Streaming SHA-256 hashing for constant-memory change detection."""

import hashlib
from pathlib import Path

CHUNK_SIZE = 1024 * 1024  # 1 MiB


def sha256_file(path: Path, chunk_size: int = CHUNK_SIZE) -> str:
    """Compute hex SHA-256 digest of ``path`` by streaming fixed-size chunks."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()
