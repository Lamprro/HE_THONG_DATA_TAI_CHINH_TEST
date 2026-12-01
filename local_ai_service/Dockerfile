FROM eclipse-temurin:21-jdk-noble AS java21
FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JAVA_HOME=/opt/java/openjdk \
    PATH="/opt/java/openjdk/bin:${PATH}" \
    LOCAL_AI_DATA_DIR=/app/data \
    PORT=8765

COPY --from=java21 /opt/java/openjdk /opt/java/openjdk

RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/data /app/exports \
    && chown -R appuser:appuser /app

COPY db.properties .
COPY vendor/market_suite/runtime_package/requirements.txt /tmp/suite-constraints.txt
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt -c /tmp/suite-constraints.txt

COPY --chown=appuser:appuser lab ./lab
COPY --chown=appuser:appuser vendor ./vendor
COPY --chown=appuser:appuser web ./web
COPY --chown=appuser:appuser protocols ./protocols
COPY --chown=appuser:appuser run.py export_rankings.py ./

USER appuser

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8765\")}/api/health', timeout=3)" || exit 1

EXPOSE 8765

CMD ["sh", "-c", "python -B run.py --host 0.0.0.0 --port ${PORT}"]
