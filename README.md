# s3-backup

Personal Cloud Backup & Incremental File Sync CLI that scans a local laptop folder, detects newly added or modified files using **SHA-256** and **SQLite** sync history, and uploads them to a private versioned **Amazon S3** bucket via **Boto3**—runnable locally or inside a **Docker** container with a **read-only bind mount**.

---

## Architecture

```text
+-----------------------------------------------------------------------+
|                         Local Laptop Folder                           |
|                  Documents, photos, PDFs, and videos                  |
+-----------------------------------+-----------------------------------+
                                    |
                          Read-only bind mount (:ro)
                                    |
                                    v
+-----------------------------------------------------------------------+
|                           Docker Container                            |
|                                                                       |
|  +------------------------------+  +-------------------------------+  |
|  |        File Scanner          |  |       Change Detection        |  |
|  |     Pathlib / Watchdog       |  |           SHA-256             |  |
|  +------------------------------+  +-------------------------------+  |
|                                                                       |
|  +------------------------------+  +-------------------------------+  |
|  |        Sync History          |  |         Upload Engine         |  |
|  |           SQLite             |  |            Boto3              |  |
|  +------------------------------+  +-------------------------------+  |
+-----------------------------------+-----------------------------------+
                                    |
               Authenticated AWS API requests (IAM security)
                                    |
                                    v
+-----------------------------------------------------------------------+
|                           Amazon S3 Bucket                            |
|                   Private cloud backup with versioning                |
+-----------------------------------------------------------------------+
```

---

## Setup & Usage

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/) (or Docker).

### 1. Local CLI Usage

```bash
uv sync --extra dev

# Preview files that would be uploaded
uv run s3-backup sync --source ~/Documents --bucket my-personal-backup-bucket --dry-run

# Run incremental backup
uv run s3-backup sync --source ~/Documents --bucket my-personal-backup-bucket

# Continuous real-time sync using Watchdog
uv run s3-backup watch --source ~/Documents --bucket my-personal-backup-bucket

# Inspect tracked files and run history
uv run s3-backup status
uv run s3-backup history
```

### 2. Docker with Read-Only Bind Mount

`docker-compose.yml` mounts your local laptop directory as `:ro` so the backup container can read files without ever modifying or deleting them, while persisting SQLite sync state in a named Docker volume (`backup_state`):

```bash
cp .env.example .env
# Edit .env with S3_BACKUP_BUCKET and BACKUP_SOURCE_DIR
docker compose up --build
```

### 3. Least-Privilege IAM & Private Versioned Bucket Setup

Never commit AWS credentials to git. Supply credentials via IAM roles or environment variables, and scope your IAM user/role strictly to one bucket prefix using [iam/backup-policy.json](iam/backup-policy.json):

- `s3:ListBucket` / `s3:GetBucketVersioning` constrained by `StringLike` on `s3:prefix` (`laptop-backups/*`)
- `s3:PutObject`, `s3:GetObject`, `s3:HeadObject` scoped to `arn:aws:s3:::REPLACE_WITH_YOUR_BUCKET_NAME/laptop-backups/*`

See [iam/bucket-setup.sh](iam/bucket-setup.sh) for creating a bucket with **Block Public Access**, **Versioning Enabled**, and **AES-256 Server-Side Encryption**.

---

## Verification & Tests

```bash
uv run ruff check .
uv run mypy src/
uv run pytest --cov=s3_backup --cov-report=term-missing --cov-fail-under=90
```

All tests use `moto` to simulate a versioned Amazon S3 bucket locally (`tests/test_uploader.py`, `tests/test_sync_cli.py`) and verify incremental skips, content-based SHA-256 deduplication across `mtime` changes, multi-version S3 uploads, SQLite state persistence, and CLI commands.

---

## Design Decisions and Trade-offs

1. **Two-stage change detection (`size + mtime_ns` fast path → streaming `SHA-256`):**
   - Hashing gigabytes of unchanged videos on every backup run is slow. Checking `(size_bytes, mtime_ns)` against SQLite first skips untouched files in $O(1)$ stat time, while computing streaming 1 MiB-chunk `SHA-256` whenever metadata changes prevents unnecessary S3 uploads if a file was only touched without content edits. Use `--force-hash` to verify every byte regardless of `mtime`.

2. **Read-only Docker bind mount (`:ro`) + S3 Versioning:**
   - Mounting the host backup directory read-only protects local files from container bugs, while S3 Object Versioning protects against accidental overwrites in the cloud by retaining previous file revisions automatically.

3. **SQLite for local sync state:**
   - A single-file SQLite database avoids external database dependencies while providing transactional upserts (`ON CONFLICT(rel_path) DO UPDATE`), run audit logs, and fast status/history queries.
