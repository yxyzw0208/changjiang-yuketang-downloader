"""端到端检查本地界面：登录态 → 选课程 → 选课堂 → 下载课件。"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8765"


def shot(page, name: str) -> None:
    page.screenshot(path=str(ROOT / "data" / name), full_page=True)


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        console_errors: list[str] = []
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(f"pageerror: {e}"))
        page.goto(URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector(".course-item", timeout=60000)
        print("[step] courses loaded:", page.locator(".course-item").count(), flush=True)
        shot(page, "ui_01_courses.png")

        page.locator(".course-item").first.click()
        page.wait_for_selector(".lesson-row", timeout=60000)
        print("[step] lessons loaded:", page.locator(".lesson-row").count(), flush=True)
        shot(page, "ui_02_lessons.png")

        page.locator(".lesson-row [data-preview]").first.click()
        page.wait_for_selector(".preview-list, .preview-error", timeout=60000)
        print("[step] preview:", page.locator(".lesson-row").first.locator(".preview-box").inner_text().replace("\n", " | ")[:200], flush=True)
        shot(page, "ui_03_preview.png")

        page.locator(".lesson-row input[type=checkbox]").first.check()
        page.wait_for_function("() => !document.querySelector('#downloadBtn').disabled")
        page.locator("#downloadBtn").click()
        page.wait_for_selector(".job-item", timeout=30000)
        print("[step] job started", flush=True)
        shot(page, "ui_04_job_started.png")

        deadline = time.time() + 240
        final = None
        while time.time() < deadline:
            page.wait_for_timeout(1500)
            status_text = page.locator(".job-item .job-status").first.inner_text()
            if status_text in ("已完成", "失败"):
                final = status_text
                break
        print("[step] final status:", final, flush=True)
        print("[job]", page.locator(".job-item").first.inner_text().replace("\n", " | "), flush=True)
        shot(page, "ui_05_final.png")
        print("[console errors]", console_errors[:10], flush=True)
        browser.close()
        return 0 if final == "已完成" else 1


if __name__ == "__main__":
    sys.exit(main())
