from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .adapter import YuketangAdapter
from .browser import ApiError, AuthExpired, BrowserManager, RemoteError, UrlExpired
from .config import APP_HOST, APP_PORT, DATA_DIR, DOWNLOADS_DIR, ROOT
from .downloader import JobManager

WEB_DIR = Path(__file__).resolve().parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    browser = BrowserManager()
    adapter = YuketangAdapter(browser)
    jobs = JobManager(browser, adapter)
    app.state.browser = browser
    app.state.adapter = adapter
    app.state.jobs = jobs
    try:
        await browser.bootstrap()
    except Exception as exc:
        # 启动失败时保留 UI，稍后由用户点击登录重试。
        print(f"[startup] 浏览器初始化失败：{exc}", file=sys.stderr, flush=True)
    yield
    await jobs.close()
    await browser.close()


app = FastAPI(title="雨课堂课件下载器", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.exception_handler(AuthExpired)
async def handle_auth_expired(_, __):
    return JSONResponse(status_code=401, content={"detail": "登录态已过期，请重新登录"})


@app.exception_handler(ApiError)
async def handle_api_error(_, exc: ApiError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(RemoteError)
async def handle_remote_error(_, exc: RemoteError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(UrlExpired)
async def handle_url_expired(_, __):
    return JSONResponse(status_code=410, content={"detail": "下载地址已过期，请重试"})


class DownloadRequest(BaseModel):
    classroom_id: str = Field(min_length=1)
    course_name: str = Field(min_length=1)
    classroom_name: str = ""
    lesson_id: str = Field(min_length=1)
    activity_id: str = ""
    lesson_title: str = Field(min_length=1)
    lesson_date: str = ""


class OpenRequest(BaseModel):
    path: str


async def require_login() -> dict[str, Any]:
    browser: BrowserManager = app.state.browser
    ok, user = await browser.check_login()
    if not ok:
        raise AuthExpired()
    return user or {}


@app.get("/")
async def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/status")
async def api_status():
    browser: BrowserManager = app.state.browser
    status = await browser.status()
    status["download_dir"] = str(DOWNLOADS_DIR)
    return status


@app.post("/api/login")
async def api_login():
    browser: BrowserManager = app.state.browser
    try:
        await browser.open_login()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"打开登录窗口失败：{exc}") from exc
    return {"ok": True}


@app.get("/api/courses")
async def api_courses(identity: int = 2):
    await require_login()
    if identity not in (1, 2):
        raise HTTPException(status_code=400, detail="identity 只能是 1 或 2")
    adapter: YuketangAdapter = app.state.adapter
    return {"courses": await adapter.list_courses(identity)}


@app.get("/api/courses/{classroom_id}/lessons")
async def api_lessons(classroom_id: str):
    await require_login()
    adapter: YuketangAdapter = app.state.adapter
    return {"lessons": await adapter.list_lessons(classroom_id)}


@app.get("/api/lessons/{lesson_id}/preview")
async def api_preview(lesson_id: str):
    await require_login()
    adapter: YuketangAdapter = app.state.adapter
    return await adapter.preview(lesson_id)


@app.post("/api/downloads")
async def api_create_download(payload: DownloadRequest):
    await require_login()
    jobs: JobManager = app.state.jobs
    job = jobs.create_job(payload.model_dump())
    return {"job": job}


@app.get("/api/jobs")
async def api_list_jobs():
    jobs: JobManager = app.state.jobs
    return {"jobs": jobs.list_jobs()}


@app.post("/api/jobs/clear")
async def api_clear_jobs():
    jobs: JobManager = app.state.jobs
    return {"removed": jobs.clear_completed()}


@app.get("/api/jobs/{job_id}")
async def api_get_job(job_id: str):
    jobs: JobManager = app.state.jobs
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"job": job}


def _is_under_downloads(path: Path) -> bool:
    base = DOWNLOADS_DIR.resolve()
    resolved = path.resolve()
    return resolved == base or base in resolved.parents


@app.post("/api/open")
async def api_open(payload: OpenRequest):
    path = Path(payload.path)
    try:
        resolved = path.resolve()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="无效路径") from exc
    if not _is_under_downloads(resolved):
        raise HTTPException(status_code=403, detail="只能打开下载目录里的文件")
    if not resolved.exists():
        raise HTTPException(status_code=404, detail="文件或目录不存在")
    try:
        if os.name == "nt":
            os.startfile(str(resolved))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(resolved)])
        else:
            subprocess.Popen(["xdg-open", str(resolved)])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"打开失败：{exc}") from exc
    return {"ok": True}


@app.get("/api/health")
async def health():
    return {"ok": True}


def run() -> None:
    import uvicorn

    uvicorn.run(app, host=APP_HOST, port=APP_PORT, log_level="info")


if __name__ == "__main__":
    run()
