# s3-backup

<p align="center">
  <strong>Personal Cloud Backup &amp; Incremental File Sync CLI for Amazon S3</strong><br />
  Scans a local folder, detects new or modified files using <b>SHA-256</b> and <b>SQLite</b> sync history, and uploads them to a private versioned <b>Amazon S3</b> bucket via <b>Boto3</b>—runnable locally or inside a <b>Docker</b> container with a <b>read-only bind mount</b>.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/Amazon%20S3-Boto3-FF9900?style=for-the-badge&logo=amazonaws&logoColor=white" alt="Amazon S3" />
  <img src="https://img.shields.io/badge/SQLite-Sync%20State-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Docker-Read--Only%20Mount-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/Ruff-Linted-D7FF64?style=for-the-badge&logo=ruff&logoColor=black" alt="Ruff" />
  <img src="https://img.shields.io/badge/Mypy-Strict-2A6DB2?style=for-the-badge" alt="Mypy Strict" />
</p>

---

## System Architecture

```mermaid
flowchart LR
    classDef local fill:#1e3a8a,stroke:#60a5fa,color:#ffffff,stroke-width:2px
    classDef container fill:#0f172a,stroke:#38bdf8,color:#e2e8f0,stroke-width:2px
    classDef engine fill:#065f46,stroke:#34d399,color:#ffffff,stroke-width:2px
    classDef store fill:#4c1d95,stroke:#a78bfa,color:#ffffff,stroke-width:2px
    classDef aws fill:#9a3412,stroke:#fb923c,color:#ffffff,stroke-width:2px

    subgraph Host["Local Laptop"]
        Docs["Source Folder\n(Documents, Photos, PDFs, Videos)"]:::local
        DBFile[("SQLite State\n(sync_history.db)")]:::store
    end

    subgraph Runtime["s3-backup CLI / Docker Container"]
        Scanner["File Scanner\n(Pathlib + Watchdog)"]:::engine
        Detector["Change Detector\n(size + mtime_ns -> SHA-256)"]:::engine
        Uploader["Upload Engine\n(Boto3 put_object + AES-256)"]:::engine
    end

    subgraph Cloud["Amazon Web Services"]
        IAM["Least-Privilege IAM\n(Prefix-Scoped Policy)"]:::aws
        S3[("Private Versioned S3 Bucket\n(STANDARD_IA + SSE-S3)")]:::aws
    end

    Docs -- "Read-Only Bind Mount (:ro)" --> Scanner
    Scanner --> Detector
    Detector <--> DBFile
    Detector -- "New or Changed Files" --> Uploader
    Uploader -- "Record ETag & VersionId" --> DBFile
    Uploader -- "HTTPS + IAM Auth" --> IAM
    IAM --> S3

    class Runtime container
```

---

## Incremental Sync & Deduplication Flow

Every file passes through a **two-stage change detection pipeline** so unchanged files are skipped in $O(1)$ `stat` time and touched-but-unmodified files are never re-uploaded:

```mermaid
flowchart TD
    classDef start fill:#1d4ed8,stroke:#93c5fd,color:#ffffff,stroke-width:2px
    classDef decision fill:#334155,stroke:#cbd5e1,color:#ffffff,stroke-width:2px
    classDef skip fill:#065f46,stroke:#34d399,color:#ffffff,stroke-width:2px
    classDef hash fill:#6d28d9,stroke:#c4b5fd,color:#ffffff,stroke-width:2px
    classDef upload fill:#c2410c,stroke:#fdba74,color:#ffffff,stroke-width:2px

    A["Scan File\n(rel_path, size_bytes, mtime_ns)"]:::start --> B{"Matches SQLite\nsize_bytes & mtime_ns\n(unless --force-hash)?"}:::decision
    B -- "Yes" --> C["Fast-Path Skip\n(No hashing, no upload)"]:::skip
    B -- "No" --> D["Stream File in 1 MiB Chunks\nCompute SHA-256"]:::hash
    D --> E{"SHA-256 matches\nprior SQLite record?"}:::decision
    E -- "Yes (e.g. file touched)" --> F["Update mtime_ns in SQLite\nSkip S3 Upload"]:::skip
    E -- "No (new or edited)" --> G{"--dry-run\nenabled?"}:::decision
    G -- "Yes" --> H["Report Pending Upload\n(No S3 call, no DB write)"]:::skip
    G -- "No" --> I["Upload to S3 via Boto3\n(AES256 + STANDARD_IA + SHA-256 metadata)"]:::upload
    I --> J["Upsert SQLite Record\n(etag, version_id, sha256)"]:::hash
```

---

## Real-Time Watch Mode (`watch`)

```mermaid
sequenceDiagram
    autonumber
    participant FS as Local Folder
    participant WD as Watchdog Observer
    participant Eng as BackupSyncEngine
    participant DB as SQLite (sync_history.db)
    participant S3 as Amazon S3

    Eng->>FS: Initial full directory scan
    Eng->>DB: Check prior file metadata & hashes
    Eng->>S3: Upload any missed new/modified files
    WD->>FS: Monitor filesystem events (created / modified)
    FS-->>WD: File saved or added
    WD->>Eng: Trigger sync_path(changed_path)
    Eng->>DB: Compare size, mtime_ns, and SHA-256
    alt Content changed
        Eng->>S3: put_object (SSE-S3 AES256)
        S3-->>Eng: Return ETag & VersionId
        Eng->>DB: Upsert updated state
    else Unchanged or ignored pattern
        Eng-->>WD: Skip
    end
```

---

## Key Capabilities

| Feature | Implementation | Benefit |
| :--- | :--- | :--- |
| **Two-Stage Change Detection** | `(size_bytes, mtime_ns)` fast path $\rightarrow$ streaming `SHA-256` | Skips untouched files in $O(1)$ and avoids re-uploading touched files |
| **Read-Only Container Mount** | Docker `:ro` bind mount on `/data/source` | Container can never modify or delete your local files |
| **Versioned Cloud Storage** | S3 Object Versioning + `AES256` SSE-S3 + `STANDARD_IA` | Protects against accidental overwrites while reducing storage cost |
| **Least-Privilege IAM** | Prefix-scoped JSON policy (`laptop-backups/*`) | Limits credentials to one bucket prefix with no delete permissions |
| **Audit & Inspection** | Local SQLite DB (`files` + `sync_runs` tables) | Instant `status` and `history` queries with zero external DB setup |

---

## Setup & Usage

Requires **Python 3.11+** and [`uv`](https://docs.astral.sh/uv/) (or **Docker**).

### 1. Local CLI Usage

```bash
uv sync --extra dev

# Preview files that would be uploaded (no changes made)
uv run s3-backup sync --source ~/Documents --bucket my-personal-backup-bucket --prefix laptop-backups/ --dry-run

# Run incremental backup
uv run s3-backup sync --source ~/Documents --bucket my-personal-backup-bucket --prefix laptop-backups/

# Continuous real-time sync using Watchdog
uv run s3-backup watch --source ~/Documents --bucket my-personal-backup-bucket --prefix laptop-backups/

# Inspect tracked files and run history
uv run s3-backup status
uv run s3-backup history
```

> **Note:** If you use the least-privilege IAM policy in [iam/backup-policy.json](iam/backup-policy.json), pass `--prefix laptop-backups/` (or set `S3_BACKUP_PREFIX=laptop-backups/`), since the CLI defaults `--prefix` to `backups/`.

### 2. Docker with Read-Only Bind Mount

`docker-compose.yml` mounts your local folder as `:ro` and persists SQLite sync state in a named Docker volume (`backup_state`):

```bash
cp .env.example .env
# Edit .env with S3_BACKUP_BUCKET, BACKUP_SOURCE_DIR, AWS_ACCESS_KEY_ID, and AWS_SECRET_ACCESS_KEY
docker compose up --build
```

### 3. Least-Privilege IAM & Private Versioned Bucket Setup

Never commit AWS credentials to git. Supply credentials via IAM roles, `aws configure`, or `.env`, and scope your IAM user/role strictly to one bucket prefix using [iam/backup-policy.json](iam/backup-policy.json):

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

All tests use `moto` to simulate a versioned Amazon S3 bucket locally (`tests/test_uploader.py`, `tests/test_sync_cli.py`) and verify incremental skips, content-based `SHA-256` deduplication across `mtime` changes, multi-version S3 uploads, SQLite state persistence, and CLI commands.

---

## Design Decisions & Real-World Notes

1. **Append-only backup safety:** Deleting or renaming a local file does not delete objects in S3, and S3 Object Versioning retains previous revisions automatically.
2. **Single `put_object` uploads:** [uploader.py](src/s3_backup/uploader.py) uses `put_object` (suitable for files up to 5 GB per S3 limits) with `SHA-256` and `source-mtime-ns` stored as S3 object metadata.
3. **`STANDARD_IA` storage class:** Ideal for documents, photos, and videos; if backing up many tiny files (< 128 KB), consider `--storage-class STANDARD`.
4. **SQLite for local sync state:** A single-file SQLite database avoids external database dependencies while providing transactional upserts (`ON CONFLICT(rel_path) DO UPDATE`), run audit logs, and fast `status`/`history` queries.
