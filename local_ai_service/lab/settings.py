"""Configuration. Every value can be overridden by an environment variable; no secret is stored in code."""
import os
import secrets
import sys
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
VENDOR = SERVICE / "vendor"
WEB = SERVICE / "web"
DATA = Path(os.environ.get("LOCAL_AI_DATA_DIR") or SERVICE / "data")
WORKSPACE = SERVICE.parent.parent  # D:/HeThong_PhanTichTaiChinh

# Read-only DB access: spring.datasource.* from the main backend properties file.
DB_PROPERTIES = Path(os.environ.get("LOCAL_AI_DB_PROPERTIES")
                     or WORKSPACE / "HE_THONG_DATA_TAI_CHINH_BACKEND_JAVA" / "application-local.properties")
JDBC_JAR = Path(os.environ.get("LOCAL_AI_JDBC_JAR") or VENDOR / "postgresql-42.7.5.jar")
JAVA = os.environ.get("LOCAL_AI_JAVA", "java")
JAVAC = os.environ.get("LOCAL_AI_JAVAC", "javac")
PYTHON = sys.executable

# Real backend used to fill missing data (manual ingestion -> validation -> exact-version build).
BACKEND_URL = os.environ.get("LOCAL_AI_BACKEND_URL", "http://192.168.50.12:8080").rstrip("/")
BACKEND_USERNAME_ENV = "LOCAL_AI_BACKEND_USERNAME"
BACKEND_PASSWORD_ENV = "LOCAL_AI_BACKEND_PASSWORD"

TIMEZONE = "Asia/Ho_Chi_Minh"
MARKET_CLOSE_HOUR = 15  # a trading day is complete after 15:00 Vietnam time

# Universe readiness thresholds (same rules as verify_market_expansion.py, rank-v3).
UNIVERSE_TARGET = int(os.environ.get("LOCAL_AI_UNIVERSE_TARGET", "100"))
UNIVERSE_WINDOW_START = "2021-01-01"

# Safety caps for automatic data filling and worker jobs.
FILL_MAX_WINDOWS = int(os.environ.get("LOCAL_AI_FILL_MAX_WINDOWS", "400"))
JOB_TIMEOUT_SECONDS = int(os.environ.get("LOCAL_AI_JOB_TIMEOUT_SECONDS", "1800"))
RETENTION_KEEP_RELEASES = int(os.environ.get("LOCAL_AI_RETENTION_KEEP", "3"))
RETENTION_KEEP_LOGS = int(os.environ.get("LOCAL_AI_RETENTION_KEEP_LOGS", "30"))


def exports_dir():
    """Directory for exported rankings. Isolated automatically when LOCAL_AI_DATA_DIR is overridden in tests."""
    explicit = os.environ.get("LOCAL_AI_EXPORTS_DIR")
    if explicit:
        return Path(explicit)
    if os.environ.get("LOCAL_AI_DATA_DIR"):
        return DATA / "exports"
    return SERVICE / "exports"


def service_token():
    """Bearer token protecting this service's API. Created once, stored locally, never logged."""
    token = os.environ.get("LOCAL_AI_SERVICE_TOKEN")
    if token:
        return token
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / "service_token.txt"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


def db_properties():
    text = DB_PROPERTIES.read_text(encoding="utf-8")
    pairs = (line.split("=", 1) for line in text.splitlines()
             if "=" in line and not line.lstrip().startswith(("#", "!")))
    return {k.strip(): v.strip() for k, v in pairs}
