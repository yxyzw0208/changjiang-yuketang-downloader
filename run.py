"""启动本地服务并打开浏览器界面。"""

from __future__ import annotations

import threading
import time
import urllib.request
import webbrowser

import uvicorn

from app.config import APP_HOST, APP_PORT
from app.main import app

UI_URL = f"http://{APP_HOST}:{APP_PORT}"


def service_ready() -> bool:
    try:
        with urllib.request.urlopen(UI_URL + "/api/health", timeout=1) as resp:
            return resp.status == 200
    except Exception:
        return False


def open_ui() -> None:
    for _ in range(120):
        if service_ready():
            webbrowser.open(UI_URL)
            return
        time.sleep(0.5)
    webbrowser.open(UI_URL)


def main() -> None:
    if service_ready():
        webbrowser.open(UI_URL)
        return
    threading.Thread(target=open_ui, daemon=True).start()
    uvicorn.run(app, host=APP_HOST, port=APP_PORT, log_level="info")


if __name__ == "__main__":
    main()
