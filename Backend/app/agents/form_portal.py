"""FormPortalAgent: fills any Demo State e-Services form from the scheme YAML `portal:` map and SAVES A DRAFT.

Flow: one-time delegate ticket -> /delegate/enter (draft-only session) -> /services/{code}/apply -> fill each
step by contract ids/labels -> uploads -> #btn-save-draft -> read #draft-ref.
It never clicks #btn-submit or #btn-pay, never handles OTPs, and its browser context can only reach the portal
origin (every other request, and /pay, /submit, /profile, is aborted).

Field location reuses the prototype's self-healing chain (app/agents/portal.py): #f-<name> -> remembered
selector (procedural memory) -> <label for> text -> Gemini vision, with memory.learn on every heal."""
from __future__ import annotations

import asyncio
import logging
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import Browser, Page, Route, async_playwright
from playwright.async_api import TimeoutError as PwTimeout

from app.agents.portal import CmchisPortalAgent, PortalGaveUp, SessionExpired, TransientPortalError
from app.telemetry.latency import latency

log = logging.getLogger(__name__)
BLOCKED_PATHS = ("/pay", "/submit", "/profile", "/logout", "/oauth")
FORBIDDEN_BUTTONS = ("#btn-submit", "#btn-pay")


class PortalFormError(RuntimeError):
    """The portal rejected the input (#form-error): retrying the same values will not help."""


class FormPortalAgent(CmchisPortalAgent):
    def __init__(self, scheme: Any, base_url: str | None = None, vault: Any = None, headless: bool = True,
                 max_flow_restarts: int = 4, step_retries: int = 3, use_vision_heal: bool = True,
                 memory: Any = None) -> None:
        super().__init__(base_url, vault, headless, max_flow_restarts, step_retries, use_vision_heal, memory)
        self.scheme = scheme
        self.portal: dict[str, Any] = scheme.portal
        self.code = self.portal.get("service_code", scheme.code)
        self.origin = "{0.scheme}://{0.netloc}".format(urlparse(self.base))
        self.blocked: list[str] = []

    # ------------------------------------------------------------------ public
    async def save_draft(self, facts: dict[str, Any], documents: list[Any], access_token: str, client: Any,
                         existing_ref: str | None = None,
                         on_event: Callable[[dict[str, Any]], Any] = lambda e: None) -> dict[str, Any]:
        values = self.form_values(facts)
        with tempfile.TemporaryDirectory() as tmp:
            files = self._files(documents, Path(tmp))
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(headless=self.headless)
                try:
                    with latency.span("portal.save_draft", service=self.code):
                        return await self._with_restarts(browser, values, files, access_token, client,
                                                         existing_ref, on_event)
                finally:
                    await browser.close()

    def form_values(self, facts: dict[str, Any]) -> dict[str, str]:
        out: dict[str, str] = {}
        for step in self.portal.get("steps", []):
            for f in step.get("fields", []):
                v = facts.get(f["fact"])
                if v in (None, ""):
                    continue
                if isinstance(v, float) and v.is_integer():
                    v = int(v)
                out[f["name"]] = str(v)
        return out

    def _files(self, documents: list[Any], tmp: Path) -> dict[str, Path]:
        out: dict[str, Path] = {}
        for d in documents:
            uri = getattr(d, "uri", None) or (d.get("uri") if isinstance(d, dict) else None)
            doc_type = getattr(d, "doc_type", None) or (d.get("doc_type") if isinstance(d, dict) else None)
            if not uri or not doc_type:
                continue
            path = tmp / f"{doc_type}.pdf"
            path.write_bytes(self.vault.get(uri))
            out[doc_type] = path
        return out

    # ------------------------------------------------------------------ flow
    async def _guard(self, route: Route) -> None:
        url = urlparse(route.request.url)
        origin = f"{url.scheme}://{url.netloc}"
        if url.scheme in {"data", "blob", "about"}:
            await route.continue_()
            return
        if origin != self.origin or any(url.path.startswith(p) for p in BLOCKED_PATHS):
            self.blocked.append(route.request.url)
            await route.abort()
            return
        await route.continue_()

    async def _with_restarts(self, browser: Browser, values: dict[str, str], files: dict[str, Path],
                             access_token: str, client: Any, existing_ref: str | None,
                             on_event: Callable[[dict[str, Any]], Any]) -> dict[str, Any]:
        last: Exception | None = None
        for restart in range(self.max_flow_restarts):
            ctx = await browser.new_context()
            await ctx.route("**/*", self._guard)
            page = await ctx.new_page()
            page.set_default_timeout(8000)
            try:
                if restart:
                    self.metrics["restarts"] += 1
                    on_event({"event": "restart", "attempt": restart + 1, "reason": str(last)})
                ticket = await client.delegate_ticket(access_token)  # one-time, 60 s: a fresh one per attempt
                ref = await self._flow(page, ticket, values, files, existing_ref, on_event)
                return {"draft_ref": ref, "portal_url": f"{self.base}/my/applications/{ref}",
                        "metrics": {**self.metrics, "blocked_requests": len(self.blocked)}}
            except (SessionExpired, TransientPortalError, PwTimeout) as exc:
                last = exc
                log.info("portal draft flow restart after: %s", exc)
            finally:
                await ctx.close()
        raise PortalGaveUp(f"draft not saved after {self.max_flow_restarts} attempts: {last}")

    async def _flow(self, page: Page, ticket: str, values: dict[str, str], files: dict[str, Path],
                    existing_ref: str | None, on_event: Callable[[dict[str, Any]], Any]) -> str:
        resp = await page.goto(f"{self.base}/delegate/enter?ticket={ticket}")
        if resp is None or resp.status >= 400:
            raise TransientPortalError(f"delegate/enter returned {resp.status if resp else 'nothing'}")
        apply = self.portal.get("apply_path", f"/services/{self.code}/apply")
        url = f"{self.base}{apply}" + (f"?draft={existing_ref}" if existing_ref else "")
        steps = self.portal.get("steps", [])
        await self._open(page, url, steps[0]["title"])
        for i, step in enumerate(steps):
            await self._expect(page, step["title"])
            on_event({"event": "step", "step": step.get("n", i + 1), "title": step["title"]})
            with latency.span(f"portal.draft.step{i + 1}"):
                if step.get("fields"):
                    await self._fill(page, step["fields"], values)
                if step.get("uploads"):
                    await self._upload(page, step["uploads"], files)
                    if any(u["doc_type"] not in files for u in step["uploads"] if not u.get("optional")):
                        # "Next" would insist on every document: save the draft here and leave the rest
                        # (upload, review, pay, submit) to the citizen.
                        return await self._save(page, on_event)
                if i < len(steps) - 1:
                    await self._click(page, "#btn-next")
        return await self._save(page, on_event)

    async def _open(self, page: Page, url: str, title: str) -> None:
        for attempt in range(self.step_retries):
            resp = await page.goto(url)
            status = resp.status if resp else 0
            if status == 440 or await page.locator("#session-expired").count():
                raise SessionExpired(url)
            if status in (401, 403):
                raise TransientPortalError(f"{url} returned {status}: delegated session not accepted")
            if status < 500 and await self._title(page) == title:
                return
            self.metrics["retries"] += 1
            await asyncio.sleep(0.4 * 2 ** attempt)
        raise TransientPortalError(f"could not open {url}")

    async def _expect(self, page: Page, title: str) -> None:
        if await page.locator("#session-expired").count():
            raise SessionExpired(page.url)
        if await page.locator("#form-error").count():
            text = (await page.locator("#form-error").inner_text()).strip()
            if text:
                raise PortalFormError(f"portal rejected input: {text}")
        got = await self._title(page)
        if got != title:
            raise TransientPortalError(f"expected '{title}', got '{got}'")

    async def _click(self, page: Page, selector: str) -> None:
        if selector in FORBIDDEN_BUTTONS:  # defence in depth: the agent never submits or pays
            raise PermissionError(f"the assistant may not press {selector}")
        await page.locator(selector).click()
        await page.wait_for_load_state()

    async def _fill(self, page: Page, fields: list[dict[str, Any]], values: dict[str, str]) -> None:
        for f in fields:
            value = values.get(f["name"])
            if value is None:
                if f.get("optional"):
                    continue
                raise PortalFormError(f"no value for required field {f['name']}")
            loc = await self._locate_field(page, f["name"], f["label"])
            tag = await loc.evaluate("e => e.tagName.toLowerCase()")
            kind = (await loc.get_attribute("type") or "").lower()
            if tag == "select":
                try:
                    await loc.select_option(label=value)
                except Exception:  # noqa: BLE001 - option value instead of its label
                    await loc.select_option(value=value)
            elif kind == "radio":
                await page.locator(f'input[name="{f["name"]}"][value="{value}"]').check()
            elif kind == "checkbox":
                if value.lower() in {"yes", "true", "1"}:
                    await loc.check()
            else:
                await loc.fill(value)

    async def _upload(self, page: Page, uploads: list[dict[str, Any]], files: dict[str, Path]) -> None:
        for u in uploads:
            path = files.get(u["doc_type"])
            if path is None:  # missing documents are left for the citizen, never block the draft
                continue
            loc = await self._locate_field(page, u["name"], u["label"])
            await loc.set_input_files(str(path))

    async def _save(self, page: Page, on_event: Callable[[dict[str, Any]], Any]) -> str:
        await self._click(page, "#btn-save-draft")
        if await page.locator("#form-error").count():
            text = (await page.locator("#form-error").inner_text()).strip()
            if text:
                raise PortalFormError(f"portal rejected the draft: {text}")
        ref_el = page.locator("#draft-ref")
        if await ref_el.count() == 0:
            raise TransientPortalError("no #draft-ref after saving")
        ref = (await ref_el.inner_text()).strip()
        on_event({"event": "draft_saved", "draft_ref": ref})
        return ref

    # ------------------------------------------------------------------ self-heal (contract ids first)
    async def _locate_field(self, page: Page, name: str, label: str):
        by_id = page.locator(f'[id="f-{name}"]')
        if await by_id.count() == 1:
            return by_id
        key = f"{self.code}:{name}"
        remembered = await self._remembered(page, key)
        if remembered is not None:
            self.metrics["heals_memory"] += 1
            return remembered
        by_label = page.get_by_label(label, exact=True)
        if await by_label.count() == 1:
            self.metrics["heals_label"] += 1
            await self._learn(key, by_label, "label")
            return by_label
        by_name = page.locator(f'[name="{name}"]')
        if await by_name.count() == 1:
            self.metrics["heals_label"] += 1
            await self._learn(key, by_name, "name")
            return by_name
        if self.use_vision_heal:
            picked = await self._vision_heal(page, key, label)
            if picked is not None:
                self.metrics["heals_vision"] += 1
                await self._learn(key, picked, "vision")
                return picked
        raise TransientPortalError(f"could not locate field {name!r}")
