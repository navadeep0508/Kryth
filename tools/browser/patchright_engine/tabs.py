"""Tab management for one Patchright browser context."""

from __future__ import annotations

import logging
import json
from pathlib import Path
from typing import Any

from tools.browser.patchright_engine.errors import BrowserError, BrowserErrorCode

logger = logging.getLogger(__name__)


class TabManager:
    """Owns the tabs (pages) of one browser context."""

    def __init__(
        self,
        context: Any,
        *,
        use_cdp_ids: bool = False,
        state_file: Path | None = None,
    ) -> None:
        self._context = context
        self._tabs: dict[str, Any] = {}
        self._page_tabs: dict[int, str] = {}
        self._active_id: str | None = None
        self._counter = 0
        self._closed_ids: set[str] = set()
        # When attached to a shell-owned browser via CDP, tab ids must be the
        # CDP target ids so the shell (Rust) and Patchright (Python) refer to
        # the same tab.
        self._use_cdp_ids = use_cdp_ids
        self._state_file = state_file

    def _persist(self) -> None:
        if self._state_file is None:
            return
        try:
            import asyncio

            async def _save() -> None:
                entries = []
                for tab_id in list(self._tabs):
                    page = self._tabs.get(tab_id)
                    if page is None:
                        continue
                    try:
                        if page.is_closed():
                            continue
                        entries.append({
                            "tab_id": tab_id,
                            "url": str(page.url or ""),
                        })
                    except Exception:
                        pass
                self._state_file.parent.mkdir(parents=True, exist_ok=True)
                tmp = self._state_file.with_suffix(".tmp")
                tmp.write_text(
                    json.dumps(
                        {"active_tab_id": self._active_id, "tabs": entries},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                tmp.replace(self._state_file)

            asyncio.create_task(_save())
        except Exception as exc:
            logger.debug("Could not persist browser tab state: %s", exc)

    async def _restore(self) -> None:
        if self._use_cdp_ids or self._state_file is None or not self._state_file.is_file():
            return
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
        except Exception:
            return
        tabs = data.get("tabs") if isinstance(data, dict) else None
        if not isinstance(tabs, list):
            return
        for item in tabs[:20]:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url or url.startswith(("chrome://", "edge://", "about:")):
                continue
            try:
                await self.new_tab(url)
            except Exception as exc:
                logger.debug("Could not restore browser tab %s: %s", url, exc)
        active_id = data.get("active_tab_id") if isinstance(data, dict) else None
        if isinstance(active_id, str) and active_id in self._tabs:
            self._active_id = active_id

    def _next_id(self) -> str:
        self._counter += 1
        return f"tab-{self._counter}"

    async def _resolve_cdp_tab_id(self, page: Any) -> str | None:
        if not self._use_cdp_ids:
            return None
        session = None
        try:
            session = await self._context.new_cdp_session(page)
            info = await session.send("Target.getTargetInfo")
            target = (info or {}).get("targetInfo") or {}
            target_id = target.get("targetId")
            return str(target_id) if target_id else None
        except Exception:
            return None
        finally:
            if session is not None:
                try:
                    await session.detach()
                except Exception:
                    pass

    async def _adopt_page(self, page: Any) -> str:
        key = id(page)
        existing = self._page_tabs.get(key)
        if existing is not None and self._tabs.get(existing) is page:
            return existing
        tab_id = await self._resolve_cdp_tab_id(page) or self._next_id()
        if tab_id in self._tabs and self._tabs[tab_id] is not page:
            tab_id = self._next_id()
        self._tabs[tab_id] = page
        self._page_tabs[key] = tab_id
        if self._active_id is None or self._active_id not in self._tabs:
            self._active_id = tab_id
        try:
            page.on("close", lambda *_a, _tid=tab_id, **_k: self._forget(_tid))
        except Exception:
            pass
        return tab_id

    async def sync(self) -> None:
        """Adopt pages opened outside Patchright (e.g. shell-created tabs)."""
        pages = list(getattr(self._context, "pages", []) or [])
        if not pages:
            await self._restore()
        for page in pages:
            try:
                if page.is_closed():
                    continue
            except Exception:
                pass
            await self._adopt_page(page)
        for tab_id, page in list(self._tabs.items()):
            try:
                if page.is_closed():
                    self._forget(tab_id)
            except Exception:
                pass

    async def new_tab(self, url: str = "about:blank") -> dict[str, Any]:
        page = await self._context.new_page()
        tab_id = await self._adopt_page(page)
        self._active_id = tab_id
        if url and url != "about:blank":
            from tools.browser.patchright_engine.navigation import navigate

            await navigate(page, url)
        result = await self.describe(tab_id)
        self._persist()
        return result

    def _forget(self, tab_id: str) -> None:
        page = self._tabs.pop(tab_id, None)
        if page is not None:
            self._page_tabs.pop(id(page), None)
        self._closed_ids.add(tab_id)
        if self._active_id == tab_id:
            self._active_id = next(iter(self._tabs), None)

    async def close_tab(self, tab_id: str | None = None) -> dict[str, Any]:
        target = tab_id or self._active_id
        if not target or target not in self._tabs:
            raise BrowserError(
                BrowserErrorCode.TAB_NOT_FOUND,
                f"Tab '{target or ''}' does not exist.",
                operation="tabs.close",
                recoverable=True,
            )
        page = self._tabs.get(target)
        self._forget(target)
        try:
            if page is not None:
                await page.close()
        except Exception as exc:
            logger.debug("Tab close raised for %s: %s", target, exc)
        self._persist()
        return {"closed_tab_id": target, "active_tab_id": self._active_id}

    def switch_tab(self, tab_id: str) -> dict[str, Any]:
        if tab_id not in self._tabs:
            raise BrowserError(
                BrowserErrorCode.TAB_NOT_FOUND,
                f"Tab '{tab_id}' does not exist.",
                operation="tabs.switch",
                recoverable=True,
            )
        self._active_id = tab_id
        self._persist()
        return {"active_tab_id": tab_id}

    @property
    def active_id(self) -> str | None:
        return self._active_id

    @property
    def active_page(self) -> Any:
        if not self._active_id or self._active_id not in self._tabs:
            raise BrowserError(
                BrowserErrorCode.NO_ACTIVE_TAB,
                "No active browser tab. Open a tab first.",
                operation="tabs.active",
                recoverable=True,
            )
        return self._tabs[self._active_id]

    def page_for(self, tab_id: str | None = None) -> tuple[str, Any]:
        if tab_id is None and self._active_id is None:
            raise BrowserError(
                BrowserErrorCode.NO_ACTIVE_TAB,
                "No active browser tab. Open a tab first.",
                operation="tabs.resolve",
                recoverable=True,
            )
        target = tab_id or self._active_id
        if not target or target not in self._tabs:
            raise BrowserError(
                BrowserErrorCode.TAB_NOT_FOUND,
                f"Tab '{target or ''}' does not exist.",
                operation="tabs.resolve",
                recoverable=True,
            )
        return target, self._tabs[target]

    async def describe(self, tab_id: str) -> dict[str, Any]:
        page = self._tabs.get(tab_id)
        title = ""
        url = ""
        if page is not None:
            try:
                title = await page.title()
            except Exception:
                title = ""
            try:
                url = page.url
            except Exception:
                url = ""
        return {
            "tab_id": tab_id,
            "title": title,
            "url": url,
            "active": tab_id == self._active_id,
        }

    async def list_tabs(self) -> list[dict[str, Any]]:
        return [await self.describe(tab_id) for tab_id in list(self._tabs)]

    async def close_all(self) -> None:
        for tab_id in list(self._tabs):
            _ = self._tabs.pop(tab_id, None)
        self._active_id = None
        try:
            await self._context.close()
        except Exception:
            pass
