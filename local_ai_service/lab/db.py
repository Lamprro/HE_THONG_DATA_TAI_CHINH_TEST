"""Read-only PostgreSQL access. The service never writes to the business database directly."""
import re

import psycopg2

from . import settings


def _resolve(value):
    """Support ${ENV:default} placeholders like the Spring properties file."""
    import os
    m = re.fullmatch(r"\$\{([^:}]+)(?::([^}]*))?\}", value or "")
    return os.environ.get(m[1], m[2] or "") if m else value


def connect():
    p = settings.db_properties()
    url = re.fullmatch(r"jdbc:postgresql://([^:/]+):(\d+)/([^?]+)(?:\?.*)?", _resolve(p["spring.datasource.url"]))
    if not url:
        raise ValueError("UNSUPPORTED_DATASOURCE_URL")
    conn = psycopg2.connect(host=url[1], port=url[2], dbname=url[3],
                            user=_resolve(p["spring.datasource.username"]),
                            password=_resolve(p["spring.datasource.password"]), connect_timeout=10,
                            options="-c default_transaction_read_only=on -c statement_timeout=180000 "
                                    "-c search_path=public", application_name="local-ai-lab-readonly")
    conn.set_session(readonly=True, autocommit=True)
    return conn


def query(sql, params=None):
    with connect() as c, c.cursor() as cur:
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
