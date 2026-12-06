import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("VAKRITI_ENV_FILE", "")  # never read a real Backend/.env in tests
os.environ.setdefault("VAKRITI_USE_VERTEX", "false")
os.environ.setdefault("VAKRITI_MEMORY_EMBEDDINGS", "false")  # offline: keyword recall
os.environ.setdefault("VAKRITI_SECRETS_BACKEND", "env")  # offline: no Secret Manager in tests
# Offline by default: deterministic assistant, no secrets file, generous rate limit (the rate-limit test sets its own).
os.environ.setdefault("VAKRITI_FAKE_LLM", "true")
os.environ.setdefault("VAKRITI_SECRETS_FILE", "")
os.environ.setdefault("VAKRITI_RATE_LIMIT_PER_MIN", "1000")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.store.repo import Repo

GOOD_FACTS = {
    "beneficiary_name": "Murugesan", "state": "TN", "ration_card_number": "333012345678",
    "annual_family_income": 90000, "hospital": "Rajiv Gandhi GH", "package": "Cardiac CABG",
    "claim_amount": 120000,
}


@pytest.fixture
async def repo(tmp_path):
    r = Repo(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    await r.init()
    yield r
    await r.close()


# ---------------------------------------------------------------- Vakriti 2.0 API fixtures


def reset_settings() -> None:
    from app.config import get_settings
    from app.security.secrets import secrets

    get_settings.cache_clear()
    secrets.cache_clear()


@pytest.fixture
async def services(tmp_path):
    """Every service bound on app.core.core against a fresh SQLite DB (worker in manual mode: jobs stay queued)."""
    from app.auth import deps
    from app.bootstrap import build_services
    from app.config import get_settings
    from app.docs.vault import Vault

    reset_settings()
    deps.limiter.reset()
    deps.ip_limiter.reset()
    r = Repo(f"sqlite+aiosqlite:///{tmp_path}/api.db")
    await r.init()
    core = await build_services(get_settings(), r, vault=Vault(bucket="", local_dir=str(tmp_path / "vault")),
                                seed_memory=False, worker_mode="manual")
    yield core
    await r.close()
    reset_settings()


@pytest.fixture
async def api(services):
    import httpx

    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def login(client, role: str = "citizen", **body) -> dict:
    """Dev login -> {"Authorization": "Bearer ..."} (plus the user under the "_user" key of the returned dict)."""
    defaults = {"citizen": {"phone": "+919000000001", "name": "Murugesan"},
                "csc_operator": {"email": "op1@demo.local", "csc_id": "CSC-N-001"},
                "district_officer": {"email": "officer.north@demo.local", "district_id": "D-NORTH"},
                "platform_admin": {"email": "admin@demo.local"}}[role]
    res = await client.post("/api/dev/login", json={"role": role, **defaults, **body})
    assert res.status_code == 200, res.text
    data = res.json()
    return {"Authorization": f"Bearer {data['token']}", "_user": data["user"]}


def hdr(h: dict) -> dict:
    return {k: v for k, v in h.items() if not k.startswith("_")}


def parse_sse(text: str) -> list[tuple[str, dict]]:
    import json

    out = []
    for block in text.strip().split("\n\n"):
        event, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if event:
            out.append((event, data))
    return out


class AsgiWebSocket:
    """Drive a FastAPI websocket in the test's own event loop (TestClient runs another loop, which an aiosqlite
    engine bound to the fixture's loop cannot serve)."""

    def __init__(self, app, path: str, query: str = "") -> None:
        import asyncio

        self.inq: asyncio.Queue = asyncio.Queue()
        self.outq: asyncio.Queue = asyncio.Queue()
        scope = {"type": "websocket", "asgi": {"version": "3.0"}, "scheme": "ws", "path": path,
                 "raw_path": path.encode(), "query_string": query.encode(), "headers": [(b"host", b"test")],
                 "server": ("test", 80), "client": ("127.0.0.1", 1234), "root_path": "", "subprotocols": []}
        self.task = asyncio.create_task(app(scope, self.inq.get, self.outq.put))

    async def connect(self) -> dict:
        await self.inq.put({"type": "websocket.connect"})
        return await self._next()

    async def send_json(self, data: dict) -> None:
        import json

        await self.inq.put({"type": "websocket.receive", "text": json.dumps(data)})

    async def _next(self) -> dict:
        import asyncio

        return await asyncio.wait_for(self.outq.get(), 5)

    async def receive(self) -> dict:
        """{"close": code} or the decoded JSON message."""
        import json

        msg = await self._next()
        if msg["type"] == "websocket.close":
            return {"close": msg.get("code")}
        return json.loads(msg["text"]) if msg.get("text") is not None else {"bytes": msg.get("bytes")}

    async def disconnect(self) -> None:
        import asyncio
        import contextlib

        await self.inq.put({"type": "websocket.disconnect", "code": 1000})
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self.task, 5)


async def start_server(app, port: int, startup_timeout: float = 15.0):
    """Start uvicorn in this loop with bounded startup and shutdown (see stop_server). An unbounded
    `while not server.started` spun forever when the port was taken (uvicorn exits before `started`), and an
    unbounded `await task` waited forever for a lingering keep-alive connection: both hung the whole suite."""
    import asyncio

    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                           timeout_graceful_shutdown=3))
    task = asyncio.create_task(server.serve())
    loop = asyncio.get_running_loop()
    deadline = loop.time() + startup_timeout
    while not server.started:
        if task.done() or loop.time() > deadline:
            await stop_server(server, task)
            raise RuntimeError(f"test server on port {port} did not start")
        await asyncio.sleep(0.05)
    return server, task


async def stop_server(server, task, timeout: float = 10.0) -> None:
    import asyncio
    import contextlib

    server.should_exit = True
    # uvicorn's SystemExit on a failed bind must not escape the fixture either
    with contextlib.suppress(BaseException):
        await asyncio.wait({task}, timeout=timeout)
    if not task.done():
        server.force_exit = True
        task.cancel()
    with contextlib.suppress(BaseException):
        await task
