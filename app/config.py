from __future__ import annotations

import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    # PyInstaller：用户数据放在 exe 旁边，程序资源从解包目录读取。
    ROOT = Path(sys.executable).resolve().parent
    RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", ROOT))
else:
    ROOT = Path(__file__).resolve().parents[1]
    RESOURCE_ROOT = ROOT

WEB_DIR = RESOURCE_ROOT / "app" / "web"
DATA_DIR = ROOT / "data"
PROFILE_DIR = DATA_DIR / "profile"
STORAGE_STATE = DATA_DIR / "storage_state.json"
DOWNLOADS_DIR = ROOT / "downloads"
ERROR_LOG = DATA_DIR / "error.log"

BASE_URL = "https://changjiang.yuketang.cn"
APP_HOST = "127.0.0.1"
APP_PORT = int(os.getenv("YT_PORT", "8765"))

# 默认无头运行，只有登录时才弹出受控浏览器窗口。
# 调试时可设置 YT_HEADED=1，让主浏览器保持有头模式。
FORCE_HEADED = os.getenv("YT_HEADED", "0") == "1"

MAX_SLIDE_CONCURRENCY = int(os.getenv("YT_SLIDE_CONCURRENCY", "6"))
MAX_JOB_CONCURRENCY = int(os.getenv("YT_JOB_CONCURRENCY", "2"))
