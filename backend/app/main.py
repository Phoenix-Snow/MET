"""FastAPI 入口：API + 前端静态资源。"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .api import router
from .db import init_db
from .ingest import scan_data_dir

logger = logging.getLogger("met-multiagent")

FRONTEND_DIR = config.FRONTEND_DIR
if FRONTEND_DIR.exists():
    (FRONTEND_DIR / "app.js").parent.mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    try:
        results = scan_data_dir()
        failed = [r for r in results if r.get("error")]
        logger.info("启动扫描完成：%d 个文件，失败 %d 个", len(results), len(failed))
    except Exception as e:  # noqa: BLE001
        logger.warning("启动扫描失败（不影响服务）：%s", e)
    try:
        from . import assets
        report = assets.reconcile()
        if report["active"]:
            logger.warning("资产对账发现 %d 项缺失，已登记自愈队列", report["active"])
    except Exception as e:  # noqa: BLE001
        logger.warning("资产对账失败（不阻塞启动）：%s", e)
    try:
        from . import backup
        snapshot = backup.create_snapshot(reason="startup")
        logger.info("私有数据自动快照完成：%s（%d 个文件）", snapshot["id"], snapshot["files"])
    except Exception as e:  # noqa: BLE001
        logger.warning("启动快照失败（不影响服务）：%s", e)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="气象数智协作系统", version="0.8.1", lifespan=lifespan,
                  description="v0.7：知识库独立页面（公开/私有文档、上传、可见性管理与审计）· 公开内容云端优先、私有仅本地或抽取式。v0.6：本地 LLM 只读探测与回退、数据集标签/备注/URL 可见性、隐私守卫、GPU 仲裁（独立运行，不依赖 DSH）。")
    app.include_router(router)

    @app.middleware("http")
    async def _revalidate_frontend_assets(request, call_next):
        """始终校验 JS/CSS 的新鲜度，避免更新后仍加载旧界面脚本或样式。"""
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache, max-age=0, must-revalidate"
        return response

    @app.get("/", include_in_schema=False)
    def index():
        index_file = FRONTEND_DIR / "index.html"
        if not index_file.exists():
            return JSONResponse({"detail": "前端资源未就绪，请先构建 backend/frontend/index.html"}, status_code=503)
        # 启动页与主服务共用同一端口：主页 HTML 绝不能被浏览器缓存，
        # 否则主服务退出后再次打开会拿到旧的主页（静态资源已由启动器接管而 404），
        # 界面会一直停在「连接中…」「正在加载协作台…」。
        return FileResponse(index_file, media_type="text/html; charset=utf-8",
                            headers={"Cache-Control": "no-store, max-age=0"})

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        icon = FRONTEND_DIR / "favicon.ico"
        if icon.exists():
            return FileResponse(icon)
        return JSONResponse({}, status_code=204)

    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.app.main:app", host=config.HOST, port=config.PORT, reload=False)
