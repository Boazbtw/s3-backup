FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir uv

COPY pyproject.toml README.md ./
COPY src ./src

RUN uv sync --no-dev

ENTRYPOINT ["uv", "run", "s3-backup"]
CMD ["sync", "--source", "/data/source", "--db", "/data/state/sync_history.db"]
