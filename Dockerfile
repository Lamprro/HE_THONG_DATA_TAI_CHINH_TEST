FROM python:3.12-slim

ARG APP_BUILD_COMMIT=unknown
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    APP_BUILD_COMMIT=${APP_BUILD_COMMIT} \
    HOME=/home/appuser

RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /home/appuser/.config /home/appuser/.cache /home/appuser/.local/share \
    && chown -R appuser:appuser /home/appuser

COPY requirements.txt requirements-vnstock.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt -r requirements-vnstock.txt \
    && pip check \
    && python -c "from vnstock import Fundamental, Market, Reference; import vnstock_oapi"

COPY --chown=appuser:appuser app ./app

# Immutable build metadata: env_file/runtime values cannot shadow this file.
RUN printf '%s\n' "$APP_BUILD_COMMIT" > /app/.build-commit \
    && chmod 0444 /app/.build-commit

USER appuser

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/api/v1/health', timeout=3)" || exit 1

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers"]
