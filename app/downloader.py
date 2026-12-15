from __future__ import annotations

import asyncio
import copy
import json
import mimetypes
import os
import re
import traceback
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .adapter import YuketangAdapter
from .browser import AuthExpired, BrowserManager, RemoteError, UrlExpired
from .config import (
    DOWNLOADS_DIR,
    ERROR_LOG,
    MAX_JOB_CONCURRENCY,
    MAX_SLIDE_CONCURRENCY,
)

INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}


def safe_name(value: Any, max_len: int = 60) -> str:
    text = INVALID_FILENAME.sub("_", str(value or "")).strip().strip(".")
    text = re.sub(r"\s+", " ", text)
    if not text:
        text = "未命名"
    if text.upper() in {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
                        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}:
        text = "_" + text
    return text[:max_len].rstrip(". ") or "未命名"


def guess_ext(content_type: str, data: bytes) -> str:
    ctype = (content_type or "").lower()
    if "png" in ctype or data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if "jpeg" in ctype or "jpg" in ctype or data.startswith(b"\xff\xd8"):
        return ".jpg"
    if "webp" in ctype or (len(data) > 12 and data[8:12] == b"WEBP"):
        return ".webp"
    if "gif" in ctype or data.startswith(b"GIF8"):
        return ".gif"
    if "bmp" in ctype or data.startswith(b"BM"):
        return ".bmp"
    ext = mimetypes.guess_extension(ctype.split(";")[0].strip())
    return ext or ".jpg"


def build_pdf(image_paths: list[str], target: Path) -> None:
    """优先无损拼接 JPEG/PNG；遇到特殊格式时回退到 Pillow。"""
    import img2pdf

    tmp = target.with_suffix(".part")
    try:
        pdf_bytes = img2pdf.convert(image_paths)
        tmp.write_bytes(pdf_bytes)
        os.replace(tmp, target)
        return
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass

    from PIL import Image

    images = []
    try:
        for path in image_paths:
            with Image.open(path) as im:
                images.append(im.convert("RGB"))
        if images:
            images[0].save(
                target,
                "PDF",
                save_all=True,
                append_images=images[1:],
                resolution=144.0,
            )
    finally:
        for image in images:
            try:
                image.close()
            except Exception:
                pass
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


class JobManager:
    def __init__(self, browser: BrowserManager, adapter: YuketangAdapter) -> None:
        self.browser = browser
        self.adapter = adapter
        self.downloads_dir = DOWNLOADS_DIR
        self.downloads_dir.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._job_sem = asyncio.Semaphore(MAX_JOB_CONCURRENCY)
        self._slide_sem = asyncio.Semaphore(MAX_SLIDE_CONCURRENCY)

    def _now(self) -> str:
        return datetime.now().astimezone().isoformat(timespec="seconds")

    def create_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        job_id = uuid.uuid4().hex[:10]
        job: dict[str, Any] = {
            "id": job_id,
            "status": "queued",
            "course_name": payload["course_name"],
            "classroom_id": payload["classroom_id"],
            "classroom_name": payload.get("classroom_name") or "",
            "lesson_id": payload["lesson_id"],
            "activity_id": payload.get("activity_id") or "",
            "lesson_title": payload["lesson_title"],
            "lesson_date": payload.get("lesson_date") or "",
            "created_at": self._now(),
            "started_at": None,
            "finished_at": None,
            "total": 0,
            "done": 0,
            "message": "排队中",
            "presentations": [],
            "output_dir": "",
            "pdf_path": "",
            "error": "",
        }
        self._jobs[job_id] = job
        self._tasks[job_id] = asyncio.create_task(self._run(job))
        return copy.deepcopy(job)

    def list_jobs(self) -> list[dict[str, Any]]:
        return [
            copy.deepcopy(job)
            for job in sorted(self._jobs.values(), key=lambda j: j["created_at"], reverse=True)
        ]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        job = self._jobs.get(job_id)
        return copy.deepcopy(job) if job else None

    def clear_completed(self) -> int:
        ids = [jid for jid, job in self._jobs.items() if job["status"] in ("done", "error")]
        for jid in ids:
            self._jobs.pop(jid, None)
            self._tasks.pop(jid, None)
        return len(ids)

    async def close(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _safe_dir(self, path: Path) -> Path:
        base = self.downloads_dir.resolve()
        resolved = path.resolve()
        if resolved != base and base not in resolved.parents:
            raise ValueError("目标目录超出了下载目录")
        return resolved

    async def _run(self, job: dict[str, Any]) -> None:
        try:
            async with self._job_sem:
                job["status"] = "running"
                job["started_at"] = self._now()
                job["message"] = "正在解析课堂课件…"
                await self._execute(job)
        except asyncio.CancelledError:
            job["status"] = "error"
            job["message"] = "任务已取消"
            job["finished_at"] = self._now()
            raise
        except AuthExpired:
            job["status"] = "error"
            job["error"] = "AUTH_EXPIRED"
            job["message"] = "登录态已过期，请点击“登录”重新扫码"
            job["finished_at"] = self._now()
        except UrlExpired:
            job["status"] = "error"
            job["error"] = "URL_EXPIRED"
            job["message"] = "课件下载地址已过期，请重试"
            job["finished_at"] = self._now()
        except Exception as exc:
            job["status"] = "error"
            job["error"] = type(exc).__name__
            job["message"] = str(exc) or "下载失败"
            job["finished_at"] = self._now()
            try:
                ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
                with ERROR_LOG.open("a", encoding="utf-8") as fh:
                    fh.write(f"\n[{self._now()}] job={job['id']} lesson={job['lesson_id']}\n")
                    fh.write(traceback.format_exc())
            except Exception:
                pass

    def _lesson_dir(self, job: dict[str, Any]) -> Path:
        date = job.get("lesson_date") or ""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            date = datetime.now().strftime("%Y-%m-%d")
        target = (
            self.downloads_dir
            / safe_name(job["course_name"], 50)
            / f"{date}_{safe_name(job['lesson_title'], 70)}"
        )
        return self._safe_dir(target)

    @staticmethod
    def _existing_slide(folder: Path, index: int) -> Path | None:
        for path in folder.glob(f"slide_{index:03d}.*"):
            if path.suffix.lower() in IMAGE_EXTS and path.is_file() and path.stat().st_size > 500:
                return path
        return None

    async def _execute(self, job: dict[str, Any]) -> None:
        presentations = []
        for attempt in range(2):
            presentations = await self.adapter.lesson_presentations(job["lesson_id"])
            try:
                await self._download_all(job, presentations)
                return
            except UrlExpired:
                if attempt == 1:
                    raise
                job["message"] = "下载地址已失效，正在刷新课件链接…"

    async def _download_all(self, job: dict[str, Any], presentations: list[dict[str, Any]]) -> None:
        lesson_dir = self._lesson_dir(job)
        lesson_dir.mkdir(parents=True, exist_ok=True)

        total = sum(p["slide_count"] for p in presentations)
        job["total"] = total
        job["done"] = 0
        job["presentations"] = [
            {
                "presentation_id": p["presentation_id"],
                "title": p["title"],
                "slide_count": p["slide_count"],
            }
            for p in presentations
        ]
        job["output_dir"] = str(lesson_dir)

        ordered_paths: list[Path] = []
        downloaded_any = False
        pdf_name = f"{safe_name(job['lesson_title'], 70)}.pdf"
        pdf_path = lesson_dir / pdf_name
        manifest_path = lesson_dir / "manifest.json"
        manifest_data: dict[str, Any] = {
            "course_name": job["course_name"],
            "classroom_id": job["classroom_id"],
            "classroom_name": job["classroom_name"],
            "lesson_id": job["lesson_id"],
            "lesson_title": job["lesson_title"],
            "lesson_date": job["lesson_date"],
            "total_slides": total,
            "pdf": pdf_name,
            "generated_at": "",
            "presentations": [],
        }

        for p_idx, presentation in enumerate(presentations, start=1):
            folder_name = f"{p_idx:02d}_{safe_name(presentation['title'], 60)}"
            folder = lesson_dir / folder_name
            folder.mkdir(parents=True, exist_ok=True)
            manifest_data["presentations"].append(
                {
                    "presentation_id": presentation["presentation_id"],
                    "title": presentation["title"],
                    "slide_count": presentation["slide_count"],
                    "folder": folder_name,
                }
            )
            job["message"] = f"正在下载课件 {p_idx}/{len(presentations)}：{presentation['title']}"

            tasks = [
                self._download_slide(job, slide, folder)
                for slide in presentation["slides"]
            ]
            results = await asyncio.gather(*tasks)
            # 按幻灯片顺序组装 PDF；每个课件内部已排序。
            ordered_paths.extend(path for path, _ in results)
            if any(is_new for _, is_new in results):
                downloaded_any = True

        job["message"] = "正在生成 PDF…"
        if total and (downloaded_any or not (pdf_path.exists() and pdf_path.stat().st_size > 1000)):
            try:
                await asyncio.to_thread(build_pdf, [str(p) for p in ordered_paths], pdf_path)
            except Exception as exc:
                raise RuntimeError(f"PDF 生成失败：{exc}") from exc
        if not pdf_path.exists() or pdf_path.stat().st_size < 1000:
            raise RuntimeError("PDF 生成失败")

        manifest_data["generated_at"] = self._now()
        tmp_manifest = manifest_path.with_suffix(".part")
        tmp_manifest.write_text(
            json.dumps(manifest_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp_manifest, manifest_path)

        job["pdf_path"] = str(pdf_path)
        job["message"] = (
            "课件已存在，跳过下载" if not downloaded_any else f"完成：{total} 页已下载并生成 PDF"
        )
        job["status"] = "done"
        job["finished_at"] = self._now()

    async def _download_slide(
        self,
        job: dict[str, Any],
        slide: dict[str, Any],
        folder: Path,
    ) -> tuple[Path, bool]:
        async with self._slide_sem:
            index = int(slide["index"])
            existing = self._existing_slide(folder, index)
            if existing is not None:
                job["done"] += 1
                return existing, False
            data, headers = await self.browser.fetch_bytes(slide["url"])
            ctype = headers.get("content-type", "")
            if not ctype.lower().startswith("image/"):
                raise RemoteError(f"第 {index} 页返回了非图片内容：{ctype or '未知类型'}")
            if len(data) < 500:
                raise RemoteError(f"第 {index} 页图片内容为空")
            ext = guess_ext(ctype, data)
            target = folder / f"slide_{index:03d}{ext}"
            tmp = target.with_suffix(target.suffix + ".part")
            tmp.write_bytes(data)
            os.replace(tmp, target)
            job["done"] += 1
            return target, True
