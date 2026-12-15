from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from playwright.async_api import (
    APIResponse,
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)

from .config import BASE_URL, DATA_DIR, FORCE_HEADED, PROFILE_DIR, STORAGE_STATE


class AuthExpired(Exception):
    """当前登录态不可用。"""


class ApiError(Exception):
    """平台接口返回错误。"""


class UrlExpired(Exception):
    """临时下载地址已失效。"""


class RemoteError(Exception):
    """下载远程资源失败。"""


class BrowserManager:
    """只维护一个持久化浏览器 Profile。

    正常使用无头模式；用户点击登录时切到有头模式，扫码成功后自动切回无头。
    """

    def __init__(self) -> None:
        self._pw: Playwright | None = None
        self._ctx: BrowserContext | None = None
        self._page: Page | None = None
        self._mode = "closed"  # closed | headless | login | closing
        self._lock = asyncio.Lock()
        self._login_task: asyncio.Task | None = None
        self._user: dict[str, Any] | None = None
        self._last_error = ""
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    # ---------- 生命周期 ----------

    async def _ensure_playwright(self) -> None:
        if self._pw is None:
            self._pw = await async_playwright().start()

    async def _close_context_locked(self) -> None:
        ctx = self._ctx
        if ctx is None:
            return
        self._mode = "closing"
        self._ctx = None
        self._page = None
        try:
            await ctx.close()
        except Exception:
            pass
        await asyncio.sleep(0.6)

    async def _launch_locked(self, *, headless: bool, goto: str | None = None) -> None:
        await self._ensure_playwright()
        if self._ctx is not None:
            await self._close_context_locked()

        errors: list[str] = []
        channels: list[str | None] = ["chrome", "msedge", None]
        for channel in channels:
            kwargs: dict[str, Any] = {
                "user_data_dir": str(PROFILE_DIR),
                "headless": headless,
                "accept_downloads": True,
                "viewport": None if not headless else {"width": 1440, "height": 900},
                "args": [
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-features=ChromeWhatsNewUI",
                ],
            }
            if channel:
                kwargs["channel"] = channel
            try:
                ctx = await self._pw.chromium.launch_persistent_context(**kwargs)
                page = ctx.pages[0] if ctx.pages else await ctx.new_page()
                self._ctx = ctx
                self._page = page
                self._mode = "headless" if headless else "login"
                ctx.on("close", lambda _=None, c=ctx: self._on_ctx_closed(c))
                if goto:
                    await page.goto(goto, wait_until="domcontentloaded", timeout=60_000)
                return
            except Exception as exc:
                errors.append(f"{channel or 'bundled chromium'}: {exc}")
        self._mode = "closed"
        self._ctx = None
        self._page = None
        raise RuntimeError("浏览器启动失败：" + " | ".join(errors[-3:]))

    def _on_ctx_closed(self, ctx: BrowserContext) -> None:
        if self._ctx is ctx:
            self._ctx = None
            self._page = None
            if self._mode != "closing":
                self._mode = "closed"

    async def ensure(self) -> None:
        """确保有可用的无头/登录浏览器；已有登录窗口时保持不动。"""
        async with self._lock:
            if self._ctx is not None:
                return
            await self._launch_locked(headless=not FORCE_HEADED)
            if self._mode == "headless" and FORCE_HEADED:
                # 调试模式保留有头窗口，但逻辑上仍走普通模式。
                self._mode = "headless"

    async def close(self) -> None:
        task = self._login_task
        self._login_task = None
        if task and task is not asyncio.current_task():
            task.cancel()
        async with self._lock:
            await self._close_context_locked()
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
            self._pw = None
        self._mode = "closed"

    # ---------- 登录 ----------

    async def _probe_login(self, ctx: BrowserContext) -> tuple[bool, dict[str, Any] | None]:
        try:
            resp = await ctx.request.get(BASE_URL + "/api/v3/user/basic-info", timeout=15_000)
            if resp.status in (401, 403):
                return False, None
            if not resp.ok:
                return False, None
            data = await resp.json()
            if data.get("code") != 0:
                return False, None
            info = data.get("data") or {}
            if not info.get("id"):
                return False, None
            return True, {
                "id": str(info.get("id")),
                "name": info.get("name") or info.get("nickname") or "",
                "school": info.get("school") or "",
            }
        except Exception:
            return False, None

    async def check_login(self) -> tuple[bool, dict[str, Any] | None]:
        await self.ensure()
        ctx = self._ctx
        if ctx is None:
            return False, None
        ok, user = await self._probe_login(ctx)
        self._user = user if ok else None
        return ok, user

    async def open_login(self) -> None:
        """打开有头浏览器到登录页。若已经在登录模式，则把现有窗口置前。"""
        async with self._lock:
            if self._mode == "login" and self._ctx is not None and self._page is not None:
                try:
                    await self._page.bring_to_front()
                except Exception:
                    pass
                return
            if self._login_task and self._login_task is not asyncio.current_task():
                self._login_task.cancel()
                self._login_task = None
            await self._launch_locked(headless=False, goto=BASE_URL + "/web")
            self._user = None
            self._last_error = ""
            self._login_task = asyncio.create_task(self._watch_login())

    async def _watch_login(self) -> None:
        try:
            while True:
                await asyncio.sleep(2)
                if self._mode != "login":
                    return
                ctx = self._ctx
                if ctx is None:
                    if self._mode != "closing":
                        self._mode = "closed"
                    return
                ok, user = await self._probe_login(ctx)
                if not ok:
                    continue
                self._user = user
                try:
                    await ctx.storage_state(path=str(STORAGE_STATE))
                except Exception:
                    pass
                async with self._lock:
                    if self._ctx is not ctx or self._mode != "login":
                        return
                    await self._close_context_locked()
                    await self._launch_locked(headless=True)
                self._last_error = ""
                return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._last_error = f"切换登录态失败：{exc}"
            self._mode = "closed"

    async def bootstrap(self) -> None:
        """应用启动时调用：已验证会话则无头待命，否则弹登录页。"""
        await self.ensure()
        ok, _ = await self.check_login()
        if not ok and self._mode != "login":
            await self.open_login()

    async def status(self) -> dict[str, Any]:
        try:
            await self.ensure()
            ok, user = await self._probe_login(self._ctx) if self._ctx else (False, None)
            self._user = user if ok else None
            return {
                "logged_in": ok,
                "user": user,
                "mode": self._mode,
                "login_window_open": self._mode == "login",
                "error": self._last_error,
            }
        except Exception as exc:
            return {
                "logged_in": False,
                "user": None,
                "mode": self._mode,
                "login_window_open": self._mode == "login",
                "error": str(exc),
            }

    # ---------- 请求 ----------

    def _url(self, url_or_path: str) -> str:
        if url_or_path.startswith("http://") or url_or_path.startswith("https://"):
            return url_or_path
        return BASE_URL + url_or_path

    async def _request(
        self,
        url_or_path: str,
        *,
        method: str = "GET",
        params: dict[str, Any] | None = None,
        timeout: float = 30_000,
        retries: int = 2,
        auth_403: bool = True,
    ) -> APIResponse:
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            await self.ensure()
            ctx = self._ctx
            if ctx is None:
                raise ApiError("浏览器已关闭")
            try:
                resp = await ctx.request.fetch(
                    self._url(url_or_path),
                    method=method,
                    params=params,
                    timeout=timeout,
                    fail_on_status_code=False,
                )
                if resp.status == 401 or (auth_403 and resp.status == 403):
                    raise AuthExpired()
                if resp.status >= 500:
                    raise ApiError(f"平台服务异常（HTTP {resp.status}）")
                return resp
            except AuthExpired:
                raise
            except ApiError as exc:
                last_exc = exc
            except Exception as exc:
                last_exc = exc
            if attempt < retries:
                await asyncio.sleep(0.8 * (attempt + 1))
        raise ApiError(f"请求失败：{last_exc}")

    async def get_json(self, url_or_path: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = await self._request(url_or_path, params=params)
        try:
            data = await resp.json()
        except Exception as exc:
            raise ApiError(f"接口返回非 JSON（HTTP {resp.status}）") from exc
        code = data.get("code", data.get("errcode", 0))
        if code not in (0, "0", 200, None):
            if code in (401, 403):
                raise AuthExpired()
            msg = data.get("msg") or data.get("errmsg") or "未知错误"
            raise ApiError(f"接口错误 {code}：{msg}")
        return data

    async def fetch_bytes(self, url: str, *, timeout: float = 60_000) -> tuple[bytes, dict[str, str]]:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = await self._request(url, timeout=timeout, retries=0, auth_403=False)
                if resp.status in (401, 403, 404, 410):
                    raise UrlExpired(f"下载地址失效（HTTP {resp.status}）")
                if resp.status >= 400:
                    raise RemoteError(f"下载失败（HTTP {resp.status}）")
                body = await resp.body()
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return body, headers
            except UrlExpired:
                raise
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    await asyncio.sleep(0.7 * (attempt + 1))
        raise RemoteError(str(last_exc))
