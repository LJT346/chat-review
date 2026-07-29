# 企微/个微模拟对话素材系统 — Ubuntu Server / Docker 运行镜像
#
# 国内服务器默认走 DaoCloud 代理拉取官方 python 镜像，避免 Docker Hub 超时。
# 海外或已配置 daemon 镜像加速时，可覆盖：
#   docker compose build --build-arg PYTHON_IMAGE=python:3.12-slim-bookworm
ARG PYTHON_IMAGE=docker.m.daocloud.io/library/python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Playwright 浏览器安装到固定路径；国内镜像加速浏览器下载
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PLAYWRIGHT_DOWNLOAD_HOST=https://npmmirror.com/mirrors/playwright \
    CHAT_DATA_DIR=/app/data

WORKDIR /app

# 系统依赖：Playwright Chromium + 中文字体（导出 PNG 用）
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        fonts-noto-cjk \
        fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        -r requirements.txt \
    && playwright install --with-deps chromium

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app
COPY web ./web
COPY scripts ./scripts

RUN mkdir -p /app/data/assets /app/data/corpus /app/data/exports \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /app /ms-playwright

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health/live || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
