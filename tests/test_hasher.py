from pathlib import Path

import pytest

from s3_backup.hasher import sha256_file


def test_sha256_file_streams_multiple_chunks(tmp_path: Path) -> None:
    target = tmp_path / "sample.bin"
    payload = b"hello-s3-backup-" * 100
    target.write_bytes(payload)

    digest_small_chunks = sha256_file(target, chunk_size=16)
    digest_large_chunks = sha256_file(target, chunk_size=4096)
    assert digest_small_chunks == digest_large_chunks
    assert len(digest_small_chunks) == 64


def test_sha256_invalid_chunk_size_raises(tmp_path: Path) -> None:
    target = tmp_path / "file.txt"
    target.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="positive"):
        sha256_file(target, chunk_size=0)
