"""FastAPI 应用入口。

启动方式::

    uvicorn app.main:app --reload

打开 http://127.0.0.1:8000 即用，无需登录（内网工具，不做身份校验）。
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app import config
from app.api import assets, corpus, dialogues, export, generate, quick_replies, users
from app.db import SessionLocal, init_db

app = FastAPI(
    title="企微/个微模拟对话素材系统",
    description="提交方向 → AI 生成草稿 → 仿真预览 → 人工审核确认 → PNG 导出",
    version="1.1.0",
)

# 建表与目录初始化（幂等）
init_db()

# 业务路由
app.include_router(users.router)
app.include_router(dialogues.router)
app.include_router(generate.router)
app.include_router(corpus.router)
app.include_router(assets.router)
app.include_router(quick_replies.router)
app.include_router(export.router)
app.include_router(assets.public_router)
app.include_router(export.public_router)

# 静态资源：上传素材与导出图片直接可访问
app.mount("/static/assets", StaticFiles(directory=str(config.ASSETS_DIR)), name="assets")
app.mount("/static/exports", StaticFiles(directory=str(config.EXPORTS_DIR)), name="exports")
# 前端编辑器静态文件
app.mount("/web", StaticFiles(directory=str(config.WEB_DIR)), name="web")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    """根路径直接返回前端编辑器页面。

    Returns:
        FileResponse: ``web/index.html``。
    """
    return FileResponse(config.WEB_DIR / "index.html")


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """兼容旧部署的进程存活探针。

    Returns:
        dict[str, str]: ``{"status": "ok"}``。
    """
    return {"status": "ok"}


@app.get("/health/live", tags=["health"])
def health_live() -> dict[str, str]:
    """进程存活探针，不访问外部依赖。

    Returns:
        dict[str, str]: ``{"status": "ok"}``。
    """
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def health_ready() -> dict[str, str]:
    """数据库就绪探针。

    Returns:
        dict[str, str]: 数据库可用时返回 ``{"status": "ready"}``。

    Raises:
        HTTPException: 数据库连接或查询失败。
    """
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="数据库未就绪") from exc
    finally:
        db.close()
