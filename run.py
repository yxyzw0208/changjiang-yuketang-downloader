"""启动本地服务并打开浏览器界面。"""

from __future__ import annotations

import threading
import time
import webbrowser

import uvicorn

from app.config import APP_HOST, APP_PORT


def open_ui() -> None:
    time.sleep(1.5)
    webbrowser.open(f"http://{APP_HOST}:{APP_PORT}")


def main() -> None:
    threading.Thread(target=open_ui, daemon=True).start()
    uvicorn.run("app.main:app", host=APP_HOST, port=APP_PORT, log_level="info")


if __name__ == "__main__":
    main()
