"""Offline checks for operator recovery and the deployed HTTP browser contract."""

import importlib.util
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import build_router
from db.config_models import AuditLog
from services.agents_v2 import browser, memory
from services.auth import create_user, issue_token

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("render_server", ROOT / "browser-service/server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def test_resume_route_requires_writable_operator_and_persists_resume(frontier):
    for uid, role, read_only in (("op", "operator", False), ("analyst", "analyst", False),
                                 ("reviewer", "operator", True)):
        create_user(frontier, user_id=uid, email=f"{uid}@x", role=role, read_only=read_only)
        issue_token(frontier, uid, token=f"token-{uid}")
    frontier.commit()
    app = FastAPI()
    app.include_router(build_router(), prefix="/api")
    client = TestClient(app)
    path = "/api/agents/register_agent/resume"
    memory.pause_agent("register_agent", "core churn")
    assert client.post(path).status_code == 401
    for uid in ("analyst", "reviewer"):
        assert client.post(path, headers={"Authorization": f"Bearer token-{uid}"}).status_code == 403
        assert memory.is_paused("register_agent")
    headers = {"Authorization": "Bearer token-op"}
    assert client.post("/api/agents/missing/resume", headers=headers).status_code == 404
    result = client.post(path, headers=headers)
    assert result.status_code == 200, result.text
    assert result.json()["paused"] is False and result.json()["resumed_by"] == "user:op"
    assert not memory.is_paused("register_agent")
    rows = frontier.execute(select(AuditLog).where(AuditLog.action == "agent:resume")).scalars().all()
    assert len(rows) == 1 and rows[0].actor == "user:op" and rows[0].target == "register_agent"


class FakePage:
    url = "https://lab.example/final"

    async def goto(self, url, **kw):
        assert url == "https://lab.example/start" and kw["timeout"] == 20000
        return type("Response", (), {"status": 200})()

    async def wait_for_timeout(self, ms):
        assert ms == 1500

    async def content(self):
        return "<body>Rendered facts</body>"

    def locator(self, selector):
        assert selector == "body"
        return self

    async def inner_text(self):
        return "Rendered facts"


class FakeContext:
    closed = False

    async def new_page(self):
        return FakePage()

    async def close(self):
        self.closed = True


class FakeBrowser:
    def __init__(self):
        self.contexts = []

    async def new_context(self, **kw):
        assert kw == {"accept_downloads": False, "service_workers": "block"}
        context = FakeContext()
        self.contexts.append(context)
        return context


async def test_browser_client_and_http_server_contract_without_network():
    chromium = FakeBrowser()

    async def render(request):
        return await server.render_page(chromium, request)

    app = server.build_app(render)
    client = browser.BrowserClient("http://browser-service:3000", transport=httpx.ASGITransport(app=app))
    for _ in range(2):
        result = await client.render("https://lab.example/start")
        assert result == {"url": "https://lab.example/final", "status": 200,
                          "html": "<body>Rendered facts</body>", "text": "Rendered facts", "untrusted": True}
    assert len(chromium.contexts) == 2 and all(c.closed for c in chromium.contexts)


@pytest.mark.parametrize("url,wait", [("file:///etc/passwd", 0), ("https://user:pass@x", 0),
                                      ("https://", 0), ("https://lab.example", -1),
                                      ("https://lab.example", 10001)])
def test_browser_service_rejects_invalid_requests(url, wait):
    async def no_render(request):
        pytest.fail("invalid requests must never launch a browser")

    client = TestClient(server.build_app(no_render))
    assert client.post("/render", json={"url": url, "wait_ms": wait}).status_code == 422
    assert client.get("/health").json() == {"ok": True}


@pytest.mark.parametrize("error,status", [(TimeoutError(), 504), (RuntimeError("browser unavailable"), 502)])
async def test_browser_service_errors_are_typed_for_client(error, status):
    async def fail(request):
        raise error

    app = server.build_app(fail)
    client = browser.BrowserClient("http://browser", transport=httpx.ASGITransport(app=app))
    with pytest.raises(browser.BrowserError, match=str(status)):
        await client.render("https://lab.example")


async def test_browser_context_closes_when_navigation_fails(monkeypatch):
    async def fail(self, *args, **kw):
        raise RuntimeError("navigation failed")

    monkeypatch.setattr(FakePage, "goto", fail)
    chromium = FakeBrowser()
    with pytest.raises(RuntimeError, match="navigation failed"):
        await server.render_page(chromium, server.RenderRequest(url="https://lab.example/start"))
    assert chromium.contexts[0].closed


def test_compose_launches_http_browser_service_with_locked_dependencies():
    import tomllib

    service = yaml.safe_load((ROOT / "docker-compose.yaml").read_text())["services"]["browser-service"]
    assert service["build"]["context"] == "./browser-service" and "command" not in service
    assert service["ports"] == ["127.0.0.1:${BROWSER_PORT:-3001}:3000"]
    assert "/health" in " ".join(service["healthcheck"]["test"])
    dockerfile = (ROOT / "browser-service/Dockerfile").read_text()
    locked = {p["name"]: p["version"] for p in tomllib.loads((ROOT / "backend/uv.lock").read_text())["package"]}
    for name in ("playwright", "fastapi", "uvicorn"):
        assert f"{name}=={locked[name]}" in dockerfile
    assert '"server:app"' in dockerfile and '"3000"' in dockerfile
