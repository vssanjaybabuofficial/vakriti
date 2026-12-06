"""Portal Executor agent: fills the multi-step state portal with Playwright.

Resilience ladder per action:
  1. cached selector (#id)            - fast path
  2. accessible label (get_by_label)  - survives renamed ids/names
  3. Gemini vision self-heal          - screenshot + DOM inventory -> pick the input
Procedural memory: whichever heal found a field is remembered (skill `portal_locate`, trigger = field key)
and tried right after the cached id next time; a remembered selector that stops working is counted as a
failure and dropped once it fails more often than it works.
Step-level: retry 5xx/timeouts with backoff; restart the flow on session expiry; verify each page title.
Human fallback: Aadhaar OTP always comes from the operator (otp_provider); after exhausting retries the
caller escalates to manual filing.
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Protocol

from google.genai import types
from playwright.async_api import Browser, Page, async_playwright
from playwright.async_api import TimeoutError as PwTimeout
from pydantic import BaseModel

from app import gemini
from app.config import get_settings
from app.docs.vault import Vault
from app.telemetry.latency import latency

log = logging.getLogger(__name__)

OtpProvider = Callable[[], Awaitable[str]]
OnEvent = Callable[[dict[str, Any]], Any]


class PortalAdapter(Protocol):
    async def submit(self, case: Any, otp_provider: OtpProvider, on_event: OnEvent) -> dict[str, Any]: ...
    async def check_status(self, arn: str) -> dict[str, Any]: ...


class SessionExpired(Exception):
    pass


class TransientPortalError(Exception):
    pass


class PortalGaveUp(Exception):
    pass


STEP_FIELDS: dict[int, list[tuple[str, str]]] = {
    1: [("beneficiary_name", "Patient Name"), ("ration_card_number", "Ration Card (Smart Card) No"),
        ("district", "District"), ("mobile", "Registered Mobile")],
    2: [("hospital", "Empanelled Hospital"), ("package", "Procedure / Package"), ("claim_amount", "Claim Amount (Rs)")],
}
STEP_TITLES = {1: "Beneficiary Details", 2: "Treatment Details", 3: "Upload Documents", 4: "Review & Submit"}
UPLOADS = [("ration_card", "Ration Card"), ("aadhaar", "Aadhaar"), ("hospital_estimate", "Hospital Estimate"),
           ("income_certificate", "Income Certificate"), ("affidavit", "Self Declaration (optional)")]


class HealPick(BaseModel):
    element_id: str
    confidence: float


class CmchisPortalAgent:
    def __init__(self, base_url: str | None = None, vault: Vault | None = None, headless: bool = True,
                 max_flow_restarts: int = 6, step_retries: int = 3, use_vision_heal: bool = True,
                 memory: Any = None):
        self.base = (base_url or get_settings().portal_base_url).rstrip("/")
        self.vault = vault or Vault()
        self.headless = headless
        self.max_flow_restarts = max_flow_restarts
        self.step_retries = step_retries
        self.use_vision_heal = use_vision_heal
        self.memory = memory
        self.metrics: dict[str, int] = {"heals_label": 0, "heals_vision": 0, "heals_memory": 0, "retries": 0,
                                        "restarts": 0}

    # ------------------------------------------------------------------ public
    async def submit(self, case: Any, otp_provider: OtpProvider, on_event: OnEvent) -> dict[str, Any]:
        values = self._values(case)
        with tempfile.TemporaryDirectory() as tmp:
            files = self._materialize_docs(case, Path(tmp))
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(headless=self.headless)
                try:
                    with latency.span("portal.submit", case=case.id):
                        return await self._submit_with_restarts(browser, values, files, otp_provider, on_event)
                finally:
                    await browser.close()

    async def check_status(self, arn: str) -> dict[str, Any]:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=self.headless)
            try:
                page = await browser.new_page()
                for attempt in range(self.step_retries):
                    resp = await page.goto(f"{self.base}/status?arn={arn}")
                    if resp and resp.status < 500:
                        break
                    await asyncio.sleep(0.5 * 2**attempt)
                el = page.locator("#status")
                if await el.count() == 0:
                    return {"arn": arn, "status": "unknown", "text": (await page.inner_text("body"))[:200]}
                return {"arn": arn, "status": await el.get_attribute("data-status"), "text": await el.inner_text()}
            finally:
                await browser.close()

    # ------------------------------------------------------------------ flow
    async def _submit_with_restarts(self, browser: Browser, values: dict[str, str], files: dict[str, Path],
                                    otp_provider: OtpProvider, on_event: OnEvent) -> dict[str, Any]:
        last_error: Exception | None = None
        otp_cache: list[str] = []
        for restart in range(self.max_flow_restarts):
            ctx = await browser.new_context()
            page = await ctx.new_page()
            page.set_default_timeout(8000)
            try:
                if restart:
                    self.metrics["restarts"] += 1
                    on_event({"event": "restart", "attempt": restart + 1, "reason": str(last_error)})
                arn = await self._flow(page, values, files, otp_provider, on_event, otp_cache)
                return {"arn": arn, "restarts": restart, **self.metrics}
            except (SessionExpired, TransientPortalError, PwTimeout) as exc:
                last_error = exc
                log.info("portal flow restart after: %s", exc)
            finally:
                await ctx.close()
        raise PortalGaveUp(f"portal failed after {self.max_flow_restarts} attempts: {last_error}")

    async def _flow(self, page: Page, values: dict[str, str], files: dict[str, Path], otp_provider: OtpProvider,
                    on_event: OnEvent, otp_cache: list[str]) -> str:
        await self._goto(page, f"{self.base}/claim/start", expect=STEP_TITLES[1])
        for step in (1, 2):
            await self._retry_step(page, step, lambda s=step: self._fill_step(page, s, values), on_event)
        await self._retry_step(page, 3, lambda: self._upload_step(page, files), on_event)
        await self._retry_step(page, 4, lambda: self._review_step(page), on_event)
        return await self._otp_step(page, otp_provider, on_event)

    async def _retry_step(self, page: Page, step: int, do: Callable[[], Awaitable[None]], on_event: OnEvent) -> None:
        for attempt in range(1, self.step_retries + 1):
            await self._check_page(page, STEP_TITLES[step])
            on_event({"event": "step", "step": step, "title": STEP_TITLES[step], "attempt": attempt})
            try:
                with latency.span(f"portal.step{step}"):
                    await do()
                return
            except TransientPortalError:
                self.metrics["retries"] += 1
                await asyncio.sleep(0.5 * 2 ** (attempt - 1))
                await self._goto(page, f"{self.base}/claim/step/{step}", expect=STEP_TITLES[step])
        raise TransientPortalError(f"step {step} failed {self.step_retries} times")

    async def _goto(self, page: Page, url: str, expect: str) -> None:
        for attempt in range(self.step_retries):
            resp = await page.goto(url)
            status = resp.status if resp else 0
            if status == 440 or await page.locator("#session-expired").count():
                raise SessionExpired(url)
            if status < 500 and await self._title(page) == expect:
                return
            self.metrics["retries"] += 1
            await asyncio.sleep(0.5 * 2**attempt)
        raise TransientPortalError(f"could not load {url}")

    async def _title(self, page: Page) -> str:
        el = page.locator("#page-title")
        return (await el.inner_text()).strip() if await el.count() else ""

    async def _check_page(self, page: Page, expect: str) -> None:
        if await page.locator("#session-expired").count():
            raise SessionExpired(page.url)
        title = await self._title(page)
        if title in {"Service Unavailable", ""}:
            raise TransientPortalError(f"server error at {page.url}")
        if title != expect:
            raise TransientPortalError(f"expected '{expect}', got '{title}'")

    async def _after_submit(self, page: Page) -> None:
        if await page.locator("#session-expired").count():
            raise SessionExpired(page.url)
        if await page.locator("#form-error").count():
            raise RuntimeError(f"portal rejected input: {await page.locator('#form-error').inner_text()}")
        if await self._title(page) == "Service Unavailable":
            raise TransientPortalError("server error on submit")

    # ------------------------------------------------------------------ steps
    async def _fill_step(self, page: Page, step: int, values: dict[str, str]) -> None:
        for key, label in STEP_FIELDS[step]:
            locator = await self._locate(page, key, label)
            await locator.fill(values.get(key, ""))
        await page.locator("button[type=submit]").click()
        await page.wait_for_load_state()
        await self._after_submit(page)

    async def _upload_step(self, page: Page, files: dict[str, Path]) -> None:
        for key, label in UPLOADS:
            if key in files:
                locator = await self._locate(page, key, label)
                await locator.set_input_files(str(files[key]))
        await page.locator("button[type=submit]").click()
        await page.wait_for_load_state()
        await self._after_submit(page)

    async def _review_step(self, page: Page) -> None:
        await (await self._locate(page, "declare", "I declare the above is true")).check()
        await page.locator("#submit-claim").click()
        await page.wait_for_load_state()
        await self._after_submit(page)

    async def _otp_step(self, page: Page, otp_provider: OtpProvider, on_event: OnEvent) -> str:
        if await self._title(page) != "Aadhaar OTP Verification":
            await self._check_page(page, "Aadhaar OTP Verification")
        for attempt in range(1, 3 + 1):
            on_event({"event": "otp_wait", "attempt": attempt})
            with latency.span("portal.otp_human_wait"):
                otp = await otp_provider()
            await page.locator("#otp").fill(otp)
            await page.locator("#verify-otp").click()
            await page.wait_for_load_state()
            if await page.locator("#arn").count():
                arn = (await page.locator("#arn").inner_text()).strip()
                on_event({"event": "submitted", "arn": arn})
                return arn
            if await page.locator("#otp-locked").count():
                raise PortalGaveUp("OTP locked after too many attempts")
            on_event({"event": "otp_invalid", "attempt": attempt})
        raise PortalGaveUp("OTP not accepted")

    # ------------------------------------------------------------------ self-heal
    async def _locate(self, page: Page, key: str, label: str):
        by_id = page.locator(f"#{key}")
        if await by_id.count() == 1:
            return by_id
        remembered = await self._remembered(page, key)
        if remembered is not None:
            self.metrics["heals_memory"] += 1
            return remembered
        by_label = page.get_by_label(label, exact=True)
        if await by_label.count() == 1:
            self.metrics["heals_label"] += 1
            await self._learn(key, by_label, "label")
            return by_label
        if self.use_vision_heal:
            picked = await self._vision_heal(page, key, label)
            if picked is not None:
                self.metrics["heals_vision"] += 1
                await self._learn(key, picked, "vision")
                return picked
        raise TransientPortalError(f"could not locate field {key!r}")

    async def _remembered(self, page: Page, key: str):
        if self.memory is None:
            return None
        proc = await self.memory.procedure("portal_locate", key)
        if proc is None:
            return None
        loc = page.locator(proc["steps"]["selector"])
        if await loc.count() == 1:
            await self.memory.learn("portal_locate", key, proc["steps"], success=True)
            return loc
        await self.memory.learn("portal_locate", key, proc["steps"], success=False)
        return None

    async def _learn(self, key: str, locator: Any, how: str) -> None:
        if self.memory is None:
            return
        element_id = await locator.get_attribute("id")
        if element_id:
            log.info("portal: learned selector for %s via %s", key, how)
            await self.memory.learn("portal_locate", key, {"selector": f'[id="{element_id}"]'}, success=True)

    async def _vision_heal(self, page: Page, key: str, label: str):
        inventory = await page.evaluate("""() => [...document.querySelectorAll('input,select,textarea')]
            .filter(e => e.type !== 'hidden')
            .map(e => ({id: e.id, type: e.type, label: (document.querySelector(`label[for="${e.id}"]`)||{}).innerText||''}))""")
        shot = await page.screenshot(full_page=True)
        try:
            pick = await gemini.structured(
                get_settings().flash_model,
                [types.Part.from_bytes(data=shot, mime_type="image/png"),
                 f"Which input is for '{label}' (semantic field '{key}')? Inputs: {inventory}. Return its id."],
                HealPick,
            )
        except Exception:  # noqa: BLE001
            return None
        if pick.confidence < 0.6 or not pick.element_id:
            return None
        loc = page.locator(f'[id="{pick.element_id}"]')
        return loc if await loc.count() == 1 else None

    # ------------------------------------------------------------------ data
    @staticmethod
    def _values(case: Any) -> dict[str, str]:
        f = case.facts
        return {
            "beneficiary_name": str(f.get("beneficiary_name", "")),
            "ration_card_number": str(f.get("ration_card_number", "")),
            "district": str(f.get("district", "North District")),
            "mobile": str(f.get("phone", "9000000000")),
            "hospital": str(f.get("hospital", "")),
            "package": str(f.get("package", "")),
            "claim_amount": str(int(float(f.get("claim_amount", 0) or 0))),
        }

    def _materialize_docs(self, case: Any, tmp: Path) -> dict[str, Path]:
        out: dict[str, Path] = {}
        for doc_type, info in (case.documents or {}).items():
            uri = info.get("uri")
            if not uri or info.get("status") != "verified":
                continue
            suffix = ".txt" if uri.endswith(".txt") else ".pdf"
            path = tmp / f"{doc_type}{suffix}"
            path.write_bytes(self.vault.get(uri))
            out[doc_type] = path
        return out
