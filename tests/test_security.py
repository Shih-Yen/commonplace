"""LocalOnlyMiddleware: Host / Origin / Sec-Fetch-Site guard (Phase 0)."""
from __future__ import annotations

from typing import Any

import pytest

from backend.api.security import LocalOnlyMiddleware, allowed_hosts_from_env, origin_allowed

EXT_ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
MISSING = "/api/papers/__no_such_paper__/pdf"  # 404 once past the guard, so no side effects


def _post_missing(client: Any, headers: dict[str, str] | None = None) -> Any:
    return client.post(MISSING, headers=headers or {}, files={"file": ("x.pdf", b"%PDF-1.4\n", "application/pdf")})


# ---- Host header (DNS rebinding) -----------------------------------------------------
@pytest.mark.parametrize("host", ["evil.example", "evil.example:8766", "127.0.0.1.nip.io:8766", "192.168.1.20:8766"])
def test_foreign_host_is_rejected_even_for_reads(client: Any, host: str) -> None:
    r = client.get("/api/health", headers={"host": host})
    assert r.status_code == 403
    assert "Host not allowed" in r.json()["detail"]


@pytest.mark.parametrize("host", ["127.0.0.1:8766", "localhost:8766", "[::1]:8766", "LOCALHOST:8766"])
def test_loopback_hosts_are_allowed(client: Any, host: str) -> None:
    assert client.get("/api/health", headers={"host": host}).status_code == 200


def test_rf_allowed_hosts_env_extends_the_list() -> None:
    hosts = allowed_hosts_from_env("mybox.local, Other.Lan:9000")
    assert {"mybox.local", "other.lan", "127.0.0.1", "localhost"} <= hosts


# ---- Unsafe methods: Origin ----------------------------------------------------------
@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "http://evil.example:8766", "null", "http://127.0.0.1:9999", "http://localhost:3000"],
)
def test_cross_site_post_is_rejected(client: Any, origin: str) -> None:
    r = _post_missing(client, {"origin": origin})
    assert r.status_code == 403
    assert "Cross-site request blocked" in r.json()["detail"]


def test_rejected_post_has_no_side_effect(client: Any, db: Any) -> None:
    def count() -> int:
        return db.execute("SELECT COUNT(*) FROM inbox_items").fetchone()[0]

    before = count()
    r = client.post("/api/inbox", headers={"origin": "https://evil.example"}, json={"url": "https://evil.example/x"})
    assert r.status_code == 403
    assert count() == before
    ok = client.post("/api/inbox", headers={"origin": EXT_ORIGIN}, json={"url": "https://journal.example/paper"})
    assert ok.status_code == 200
    assert count() == before + 1


@pytest.mark.parametrize(
    "origin",
    [
        "http://127.0.0.1:8766",  # same origin
        "http://localhost:8766",  # same server, other loopback spelling
        "http://localhost:5173",  # Vite dev server
        "http://127.0.0.1:5174",  # Vite dev server (test instance)
        EXT_ORIGIN,
        "moz-extension://0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0",
        "safari-web-extension://8E2B4C1A-1234-4ABC-9DEF-0123456789AB",
    ],
)
def test_allowed_origins_pass_the_guard(client: Any, origin: str) -> None:
    assert _post_missing(client, {"origin": origin}).status_code == 404


def test_requests_without_origin_pass(client: Any) -> None:
    """curl, ./rf and agent automations send no Origin header."""
    assert _post_missing(client).status_code == 404


# ---- Unsafe methods: Sec-Fetch-Site --------------------------------------------------
def test_cross_site_fetch_metadata_is_rejected_without_origin(client: Any) -> None:
    assert _post_missing(client, {"sec-fetch-site": "cross-site"}).status_code == 403


def test_extension_is_exempt_from_fetch_metadata_check(client: Any) -> None:
    r = _post_missing(client, {"origin": EXT_ORIGIN, "sec-fetch-site": "cross-site"})
    assert r.status_code == 404


def test_same_origin_fetch_metadata_passes(client: Any) -> None:
    r = _post_missing(client, {"origin": "http://127.0.0.1:8766", "sec-fetch-site": "same-origin"})
    assert r.status_code == 404


def test_safe_methods_ignore_origin(client: Any) -> None:
    r = client.get("/api/health", headers={"origin": "https://evil.example", "sec-fetch-site": "cross-site"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers  # CORS still hides the response body


# ---- Response headers & middleware order ---------------------------------------------
def test_security_headers_on_every_response(client: Any) -> None:
    for r in (client.get("/api/health"), _post_missing(client, {"origin": "https://evil.example"})):
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "no-referrer"
        assert r.headers["x-frame-options"] == "SAMEORIGIN"  # not DENY: the reader iframes viewer.html


def test_cors_wraps_the_guard_so_403s_carry_cors_headers(client: Any) -> None:
    """LocalOnlyMiddleware is registered before CORSMiddleware, so CORS is outermost."""
    r = client.post(MISSING, headers={"origin": EXT_ORIGIN, "host": "evil.example"})
    assert r.status_code == 403
    assert r.headers.get("access-control-allow-origin") == EXT_ORIGIN


def test_middleware_registration_order() -> None:
    from fastapi.middleware.cors import CORSMiddleware

    from backend.api.main import app

    classes = [m.cls for m in app.user_middleware]
    assert classes.index(CORSMiddleware) < classes.index(LocalOnlyMiddleware)  # index 0 = outermost


# ---- Pure helpers --------------------------------------------------------------------
@pytest.mark.parametrize(
    ("origin", "host_port", "ok"),
    [
        ("http://127.0.0.1:8765", "8765", True),
        ("http://localhost:8765", "8765", True),
        ("https://localhost", "443", True),
        ("http://127.0.0.1:8765/", "8765", False),  # an Origin never has a path
        ("http://user@127.0.0.1:8765", "8765", False),
        ("chrome-extension://abc/def", "8765", False),
        ("file://", "8765", False),
    ],
)
def test_origin_allowed(origin: str, host_port: str, ok: bool) -> None:
    assert origin_allowed(origin, host_port, allowed_hosts_from_env("")) is ok
