# Sandbox for `cmd` background tasks: no network (docker run --network none), no secrets,
# read-only root, CPU/memory/pids caps set by services/background/sandbox.py.
FROM python:3.12-slim
RUN pip install --no-cache-dir duckdb==1.1.3 pandas==2.2.3 pyarrow==18.1.0 && useradd -m -u 10001 sandbox
USER sandbox
WORKDIR /out
