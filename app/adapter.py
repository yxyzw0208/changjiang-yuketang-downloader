from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from .browser import ApiError, BrowserManager


class YuketangAdapter:
    """长江雨课堂接口适配层。"""

    def __init__(self, browser: BrowserManager) -> None:
        self.browser = browser

    async def list_courses(self, identity: int = 2) -> list[dict[str, Any]]:
        data = await self.browser.get_json(
            "/v2/api/web/courses/list", params={"identity": str(identity)}
        )
        raw = (data.get("data") or {}).get("list") or []
        out: list[dict[str, Any]] = []
        if identity == 2:
            for item in raw:
                course = item.get("course") or {}
                teacher = item.get("teacher") or {}
                out.append(
                    {
                        "classroom_id": str(item.get("classroom_id") or ""),
                        "course_id": str(course.get("id") or ""),
                        "course_name": course.get("name") or item.get("name") or "未命名课程",
                        "classroom_name": item.get("name") or "",
                        "teacher": teacher.get("name") or "",
                        "term": item.get("term") or 0,
                        "time": item.get("time") or 0,
                        "identity": 2,
                    }
                )
        else:
            for item in raw:
                for room in item.get("classrooms") or []:
                    out.append(
                        {
                            "classroom_id": str(room.get("id") or ""),
                            "course_id": str(item.get("id") or ""),
                            "course_name": item.get("name") or "未命名课程",
                            "classroom_name": room.get("name") or "",
                            "teacher": "",
                            "term": room.get("term") or 0,
                            "time": room.get("time") or item.get("update_time") or 0,
                            "identity": 1,
                        }
                    )
        return [c for c in out if c["classroom_id"]]

    async def list_lessons(self, classroom_id: str) -> list[dict[str, Any]]:
        lessons: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in range(30):
            data = await self.browser.get_json(
                f"/v2/api/web/logs/learn/{classroom_id}",
                params={"actype": "-1", "page": str(page), "offset": "20", "sort": "-1"},
            )
            payload = data.get("data") or {}
            activities = payload.get("activities") or []
            if not activities:
                break
            added = 0
            for act in activities:
                if act.get("type") != 14:
                    continue
                lesson_id = str(act.get("courseware_id") or "")
                if not lesson_id or lesson_id in seen:
                    continue
                seen.add(lesson_id)
                added += 1
                ts = act.get("create_time") or 0
                dt = datetime.fromtimestamp(int(ts) / 1000) if ts else None
                lessons.append(
                    {
                        "lesson_id": lesson_id,
                        "activity_id": str(act.get("id") or ""),
                        "title": act.get("title") or "未命名课堂",
                        "created_at": dt.isoformat(timespec="seconds") if dt else "",
                        "date": dt.strftime("%Y-%m-%d") if dt else "",
                        "finished": bool(act.get("is_finished")),
                        "attended": bool(act.get("attend_status")),
                    }
                )
            if added == 0:
                break
            if not payload.get("has_more"):
                # 平台个别课程 has_more 状态不稳，再取一页空数据即可确认。
                continue
        return lessons

    async def lesson_presentations(self, lesson_id: str) -> list[dict[str, Any]]:
        """返回课堂里的全部课件及每页幻灯片的最新临时地址。"""
        info = await self.browser.get_json(
            "/api/v3/classroom-report/student/lesson-info",
            params={"lesson_id": lesson_id},
        )
        data = info.get("data") or {}
        pids = [str(p) for p in (data.get("presentationIds") or [])]
        if not pids:
            raise ApiError("这个课堂没有可下载的课件")
        results = await asyncio.gather(
            *(self._one_presentation(lesson_id, pid) for pid in pids),
            return_exceptions=True,
        )
        presentations: list[dict[str, Any]] = []
        errors: list[str] = []
        for idx, result in enumerate(results, start=1):
            if isinstance(result, Exception):
                errors.append(f"第 {idx} 个课件：{result}")
                continue
            if result:
                presentations.append(result)
        if errors:
            raise ApiError("; ".join(errors))
        if not presentations:
            raise ApiError("没有取得课件内容")
        return presentations

    async def _one_presentation(self, lesson_id: str, pid: str) -> dict[str, Any]:
        ppt_data, meta_data = await asyncio.gather(
            self.browser.get_json(
                "/api/v3/classroom-report/student/ppt",
                params={"lesson_id": lesson_id, "presentationId": pid},
            ),
            self.browser.get_json(
                "/api/v3/lesson-summary/student/presentation",
                params={"lesson_id": lesson_id, "presentation_id": pid},
            ),
            return_exceptions=True,
        )
        meta = {}
        if isinstance(meta_data, dict):
            meta = (meta_data.get("data") or {}).get("presentation") or {}
        slides: list[dict[str, Any]] = []
        if isinstance(ppt_data, dict):
            raw_slides = (ppt_data.get("data") or {}).get("slideList") or []
            for i, slide in enumerate(raw_slides, start=1):
                url = slide.get("cover")
                if not url:
                    continue
                slides.append(
                    {
                        "id": str(slide.get("id") or ""),
                        "index": int(slide.get("index") or i),
                        "url": url,
                    }
                )
        if not slides and isinstance(meta_data, dict):
            for i, slide in enumerate((meta_data.get("data") or {}).get("slides") or [], start=1):
                url = slide.get("cover")
                if url:
                    slides.append(
                        {
                            "id": str(slide.get("id") or ""),
                            "index": int(slide.get("index") or i),
                            "url": url,
                        }
                    )
        if not slides:
            raise ApiError("课件里没有幻灯片")
        slides.sort(key=lambda s: s["index"])
        return {
            "presentation_id": pid,
            "title": meta.get("title") or f"课件 {pid[-6:]}",
            "width": meta.get("width") or 0,
            "height": meta.get("height") or 0,
            "slides": slides,
            "slide_count": len(slides),
        }

    async def preview(self, lesson_id: str) -> dict[str, Any]:
        presentations = await self.lesson_presentations(lesson_id)
        return {
            "lesson_id": lesson_id,
            "presentations": [
                {
                    "presentation_id": p["presentation_id"],
                    "title": p["title"],
                    "slide_count": p["slide_count"],
                    "width": p["width"],
                    "height": p["height"],
                }
                for p in presentations
            ],
            "total_slides": sum(p["slide_count"] for p in presentations),
        }
