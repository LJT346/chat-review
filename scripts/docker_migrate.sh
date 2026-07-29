#!/bin/sh
# Docker 入口：先探测数据库连通性，再执行 Alembic。
set -eu

python - <<'PY'
from __future__ import annotations

import os
import sys
from urllib.parse import urlparse

raw = os.environ.get("CHAT_DATABASE_URL", "").strip()
if not raw:
    print("[migrate] CHAT_DATABASE_URL 未设置", flush=True)
    sys.exit(1)

normalized = raw.replace("postgresql+psycopg://", "postgresql://", 1)
parsed = urlparse(normalized)
db_name = (parsed.path or "/").lstrip("/") or "?"
print(
    "[migrate] connecting "
    f"user={parsed.username!r} host={parsed.hostname!r} "
    f"port={parsed.port or 5432} db={db_name!r}",
    flush=True,
)

try:
    import psycopg

    with psycopg.connect(normalized, connect_timeout=8) as conn:
        conn.execute("SELECT 1")
    print("[migrate] database connection ok", flush=True)
except Exception as exc:
    print(f"[migrate] database connection FAILED: {exc}", flush=True)
    print(
        "[migrate] 排查建议: "
        "1) .env 主机用 host.docker.internal 或同网络容器名 postgres；"
        "2) 确认库已创建: docker exec -it postgres psql -U postgres -c '\\l'；"
        "3) 核对用户密码；"
        "4) 同网络部署时用 docker-compose.infra.yml。",
        flush=True,
    )
    sys.exit(1)
PY

exec alembic upgrade head
