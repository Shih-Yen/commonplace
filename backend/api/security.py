"""Local-only request guard for the Commonplace API.

The server binds to 127.0.0.1, but that alone does not stop other web pages in
the user's own browser from reaching it:

* **CSRF:** any site can send a "simple" cross-site request (an HTML form post,
  or ``fetch`` with a multipart body) to ``http://127.0.0.1:8765``. CORS only
  hides the *response*; the write still happens. Without this guard a page
  could overwrite a PDF in place (``replace_pdf_id``) or attach files.
* **DNS rebinding:** a page on ``evil.example`` can re-point its own hostname
  at 127.0.0.1 and then read the API "same-origin". Its requests still carry
  ``Host: evil.example``.

``LocalOnlyMiddleware`` therefore:

1. rejects every request whose ``Host`` is not a loopback name (plus any names
   in ``RF_ALLOWED_HOSTS``, comma-separated);
2. for unsafe methods (POST/PUT/PATCH/DELETE), rejects an ``Origin`` that is not
   this server, a local Vite dev server (ports 5173/5174) or a browser-extension
   origin;
3. for unsafe methods, rejects ``Sec-Fetch-Site: cross-site`` unless the origin
   is a browser extension;
4. adds ``nosniff`` / ``no-referrer`` / ``SAMEORIGIN`` headers to every response.
   ``SAMEORIGIN`` (not ``DENY``) because the reader embeds PDF.js's
   ``viewer.html`` in a same-origin iframe.

Requests with no ``Origin`` header (curl, ``./rf``, agent automations) are not
browser cross-site requests and pass unchanged.

Register it *before* ``CORSMiddleware`` in code so that CORS stays the
outermost layer: Starlette wraps later-added middleware around earlier ones,
and the 403s produced here then still carry CORS headers for extension origins.

Design: docs/plans/paperdesk-overhaul.md, Phase 0.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Awaitable, Callable, Iterable

from starlette.datastructures import MutableHeaders

Scope = dict[str, Any]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
DEV_SERVER_PORTS = frozenset({"5173", "5174"})
EXTENSION_ORIGIN_RE = re.compile(r"^(chrome-extension|moz-extension|safari-web-extension)://[A-Za-z0-9-]+$")
_HTTP_ORIGIN_RE = re.compile(r"^(https?)://([^/?#@]+)$")
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "SAMEORIGIN"),
)


def _split_host(value: str) -> tuple[str, str]:
    """Split ``host[:port]`` (including ``[v6]:port``) into lowercased name and port."""
    value = value.strip().lower()
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            return value, ""
        name, rest = value[: end + 1], value[end + 1 :]
        return name, rest[1:] if rest.startswith(":") else ""
    name, _, port = value.partition(":")
    return name, port


def allowed_hosts_from_env(raw: str | None = None) -> frozenset[str]:
    raw = os.environ.get("RF_ALLOWED_HOSTS", "") if raw is None else raw
    extra = {_split_host(h)[0] for h in raw.split(",") if h.strip()}
    return LOOPBACK_HOSTS | extra


def is_extension_origin(origin: str) -> bool:
    return bool(EXTENSION_ORIGIN_RE.match(origin))


def origin_allowed(origin: str, host_port: str, allowed_hosts: Iterable[str]) -> bool:
    """True if ``origin`` is this server (any loopback alias), a local dev server, or an extension."""
    if is_extension_origin(origin):
        return True
    m = _HTTP_ORIGIN_RE.match(origin.strip().lower())
    if not m:  # includes the opaque origin "null" (sandboxed iframes, file://)
        return False
    scheme, netloc = m.groups()
    name, port = _split_host(netloc)
    if name not in allowed_hosts:
        return False
    port = port or ("443" if scheme == "https" else "80")
    return port == (host_port or "80") or port in DEV_SERVER_PORTS


class LocalOnlyMiddleware:
    """Pure ASGI middleware (no BaseHTTPMiddleware, so FileResponse/streaming are untouched)."""

    def __init__(self, app: ASGIApp, allowed_hosts: Iterable[str] | None = None) -> None:
        self.app = app
        self.allowed_hosts = frozenset(allowed_hosts) if allowed_hosts is not None else allowed_hosts_from_env()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        reason = self._reject_reason(scope.get("method", "GET").upper(), headers)
        if reason:
            await self._forbidden(reason, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS:
                    if name not in h:
                        h.append(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)

    def _reject_reason(self, method: str, headers: dict[str, str]) -> str | None:
        host = headers.get("host")
        host_port = ""
        if host is not None:
            host_name, host_port = _split_host(host)
            if host_name not in self.allowed_hosts:
                return "Host not allowed: Commonplace only answers on 127.0.0.1/localhost."

        if method not in UNSAFE_METHODS:
            return None

        origin = headers.get("origin")
        if origin is not None:
            if not origin_allowed(origin, host_port, self.allowed_hosts):
                return "Cross-site request blocked: this origin may not modify the local library."
            if is_extension_origin(origin):
                return None
        if headers.get("sec-fetch-site", "").lower() == "cross-site":
            return "Cross-site request blocked (Sec-Fetch-Site)."
        return None

    @staticmethod
    async def _forbidden(detail: str, send: Send) -> None:
        body = json.dumps({"detail": detail}).encode("utf-8")
        raw_headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("latin-1")),
        ] + [(n.lower().encode("latin-1"), v.encode("latin-1")) for n, v in SECURITY_HEADERS]
        await send({"type": "http.response.start", "status": 403, "headers": raw_headers})
        await send({"type": "http.response.body", "body": body})
