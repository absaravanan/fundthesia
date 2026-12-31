# One image for api and worker (arm64 and amd64).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
# postgresql-client-16 (PGDG) matches the pgvector/pg16 server: hydrate.py needs pg_restore for the demo dumps.
RUN apt-get update && apt-get install -y --no-install-recommends build-essential libpq5 curl git ca-certificates gnupg \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.6.11 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
ARG INSTALL_FULL=1
RUN if [ "$INSTALL_FULL" = "1" ]; then uv sync --frozen --no-dev --extra full --no-install-project --no-cache; else uv sync --frozen --no-dev --no-install-project --no-cache; fi
ENV PATH="/app/.venv/bin:$PATH"
COPY . .
ARG CODE_VERSION=dev
ENV CODE_VERSION=${CODE_VERSION}
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
