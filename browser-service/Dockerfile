FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
# Versions match backend/uv.lock; install only the rendering service dependencies.
RUN pip install --no-cache-dir playwright==1.65.2 fastapi==0.163.0 uvicorn==0.54.0 \
    && python -m playwright install --with-deps chromium \
    && useradd --create-home browser
WORKDIR /app
COPY server.py .
USER browser
EXPOSE 3000
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "3000"]
