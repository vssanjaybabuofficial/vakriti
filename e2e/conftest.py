"""Session fixture: start the Demo portal and the Backend API as real uvicorn processes, offline.

- Portal  http://localhost:28090  (Portal/.venv)
- Backend http://localhost:28080  (Backend/.venv; jobs run in-process: VAKRITI_WORKER_MODE=inline, so the portal
  draft agent's headless Chromium is a child of the API process)
Each run gets fresh SQLite databases, vault and uploads under E2E_TMP (default: the session scratchpad's e2e/ folder,
else the system temp dir). Ports can be changed with E2E_API_PORT / E2E_PORTAL_PORT.
Servers are started in their own process group and stopped (SIGTERM, then SIGKILL) at the end of the session,
also on Ctrl+C or a failing fixture."""
from __future__ import annotations

import atexit
import contextlib
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

API_PORT = int(os.environ.get("E2E_API_PORT", "28080"))
PORTAL_PORT = int(os.environ.get("E2E_PORTAL_PORT", "28090"))
API = f"http://localhost:{API_PORT}"
PORTAL = f"http://localhost:{PORTAL_PORT}"
# Matching secrets on both sides (not the built-in dev defaults, so the wiring itself is tested).
CLIENT_SECRET = "e2e-portal-client-secret-" + secrets.token_hex(8)
WEBHOOK_SECRET = "e2e-portal-webhook-secret-" + secrets.token_hex(8)
TASK_TOKEN = "e2e-task-token-" + secrets.token_hex(8)
RATE_LIMIT = 300  # per user per minute (the IP limit is 4x); test_security hammers past it with its own user


def _tmp_base() -> Path:
    if os.environ.get("E2E_TMP"):
        return Path(os.environ["E2E_TMP"])
    scratch = Path("/private/tmp/claude-501/s/795100498226/scratchpad")
    return scratch / "e2e" if scratch.is_dir() else Path(tempfile.gettempdir()) / "vakriti-e2e"


def _port_free(port: int) -> bool:
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _clean_env() -> dict[str, str]:
    """The parent environment minus anything that could reach a cloud service or change the apps' config."""
    keep = {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER", "SHELL", "PLAYWRIGHT_BROWSERS_PATH"}
    return {k: v for k, v in os.environ.items() if k in keep}


@dataclass
class Proc:
    name: str
    popen: subprocess.Popen
    log: Path

    def tail(self, n: int = 60) -> str:
        try:
            return "\n".join(self.log.read_text(errors="replace").splitlines()[-n:])
        except OSError:
            return ""

    def stop(self) -> None:
        if self.popen.poll() is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.popen.pid, signal.SIGTERM)
        try:
            self.popen.wait(10)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.popen.pid, signal.SIGKILL)
            self.popen.wait(5)


@dataclass
class Servers:
    api: str
    portal: str
    run_dir: Path
    procs: list[Proc]
    task_token: str
    webhook_secret: str
    client_secret: str

    def logs(self) -> str:
        return "\n".join(f"----- {p.name} ({p.log}) -----\n{p.tail()}" for p in self.procs)


def _start(name: str, cmd: list[str], cwd: Path, env: dict[str, str], log: Path) -> Proc:
    cwd.mkdir(parents=True, exist_ok=True)
    fh = open(log, "wb")  # noqa: SIM115 - kept open for the child's lifetime
    popen = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             start_new_session=True)
    return Proc(name, popen, log)


def _wait_healthy(proc: Proc, url: str, timeout: float = 90.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.popen.poll() is not None:
            raise RuntimeError(f"{proc.name} exited with {proc.popen.returncode}:\n{proc.tail()}")
        with contextlib.suppress(httpx.HTTPError):
            if httpx.get(url, timeout=2).status_code == 200:
                return
        time.sleep(0.3)
    raise RuntimeError(f"{proc.name} did not become healthy at {url} in {timeout:.0f}s:\n{proc.tail()}")


@pytest.fixture(scope="session")
def servers() -> Iterator[Servers]:
    for port in (API_PORT, PORTAL_PORT):
        if not _port_free(port):
            pytest.exit(f"port {port} is already in use: stop that program (or set E2E_API_PORT/E2E_PORTAL_PORT)",
                        returncode=3)
    run_dir = _tmp_base() / time.strftime("run-%Y%m%d-%H%M%S")
    pdir, bdir = run_dir / "portal", run_dir / "backend"
    pdir.mkdir(parents=True, exist_ok=True)
    bdir.mkdir(parents=True, exist_ok=True)

    portal_env = {**_clean_env(),
                  "PORTAL_ENV": "local", "PORTAL_BASE_URL": PORTAL,
                  "PORTAL_DATABASE_URL": f"sqlite+aiosqlite:///{pdir / 'portal.db'}",
                  "PORTAL_UPLOAD_DIR": str(pdir / "uploads"), "PORTAL_JWT_KEY_FILE": str(pdir / "keys" / "jwt.pem"),
                  "PORTAL_VAKRITI_WEBHOOK_URL": f"{API}/webhooks/portal", "PORTAL_RATE_LIMIT_PER_MIN": "2000",
                  "PORTAL_DEV_OTP": "true", "PORTAL_CLIENT_SECRET": CLIENT_SECRET,
                  "PORTAL_WEBHOOK_SECRET": WEBHOOK_SECRET}
    api_env = {**_clean_env(),
               "VAKRITI_ENV": "local", "VAKRITI_AUTH_MODE": "dev", "VAKRITI_FAKE_LLM": "true",
               "VAKRITI_SECRETS_BACKEND": "env", "VAKRITI_SECRETS_FILE": "", "VAKRITI_USE_VERTEX": "false",
               "VAKRITI_MEMORY_EMBEDDINGS": "false", "VAKRITI_WORKER_MODE": "inline",
               "VAKRITI_DATABASE_URL": f"sqlite+aiosqlite:///{bdir / 'api.db'}",
               "VAKRITI_PORTAL_BASE_URL": PORTAL, "VAKRITI_PUBLIC_API_URL": API,
               "VAKRITI_PORTAL_CLIENT_SECRET": CLIENT_SECRET, "VAKRITI_PORTAL_WEBHOOK_SECRET": WEBHOOK_SECRET,
               "VAKRITI_TASKS_DEV_TOKEN": TASK_TOKEN, "VAKRITI_RATE_LIMIT_PER_MIN": str(RATE_LIMIT),
               "VAKRITI_DRAFT_UNDO_SECONDS": "2", "VAKRITI_PORTAL_AGENT_VISION_HEAL": "false",
               "VAKRITI_PORTAL_AGENT_HEADLESS": "true", "VAKRITI_KILL_SWITCH": "false"}
    procs: list[Proc] = []

    def stop_all() -> None:
        for p in reversed(procs):
            p.stop()

    atexit.register(stop_all)  # last resort if the session dies without fixture teardown
    try:
        procs.append(_start("portal", [str(ROOT / "Portal/.venv/bin/python"), "-m", "uvicorn", "portal.main:app",
                                       "--app-dir", str(ROOT / "Portal"), "--host", "127.0.0.1",
                                       "--port", str(PORTAL_PORT), "--log-level", "warning"],
                            pdir, portal_env, run_dir / "portal.log"))
        procs.append(_start("backend", [str(ROOT / "Backend/.venv/bin/python"), "-m", "uvicorn", "app.main:app",
                                        "--app-dir", str(ROOT / "Backend"), "--host", "127.0.0.1",
                                        "--port", str(API_PORT), "--log-level", "warning"],
                            bdir, api_env, run_dir / "backend.log"))
        _wait_healthy(procs[0], f"{PORTAL}/healthz")
        _wait_healthy(procs[1], f"{API}/healthz")
        srv = Servers(API, PORTAL, run_dir, procs, TASK_TOKEN, WEBHOOK_SECRET, CLIENT_SECRET)
        yield srv
    finally:
        stop_all()
        for port in (API_PORT, PORTAL_PORT):
            for _ in range(20):
                if _port_free(port):
                    break
                time.sleep(0.25)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):  # type: ignore[no-untyped-def]
    """On a failing live test, attach the tail of both server logs to the report."""
    outcome = yield
    rep = outcome.get_result()
    if rep.when == "call" and rep.failed and "servers" in item.fixturenames:
        srv = item.funcargs.get("servers")
        if srv is not None:
            rep.sections.append(("server logs", srv.logs()))
