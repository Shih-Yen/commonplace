"""Test isolation for Commonplace (docs/plans/paperdesk-overhaul.md §6.5).

This module runs before any ``backend`` import. It:

* points ``RF_ROOT_DIR`` / ``RF_DB_PATH`` / ``RF_CLOUD_BACKUP_DIR`` at a throwaway
  temp directory, so the DB, ``pdfs/``, ``config/``, ``.env`` and backups are all
  temporary, and refuses to run if the config resolves anywhere else;
* unsets LLM keys so every code path runs in ``$0`` mode;
* replaces the fastembed model with a deterministic fake (no model download);
* blocks every non-loopback network connection and DNS lookup.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import socket
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(tempfile.mkdtemp(prefix="rf-pytest-")).resolve()

os.environ["RF_ROOT_DIR"] = str(TMP_ROOT)
os.environ["RF_DB_PATH"] = str(TMP_ROOT / "data" / "research.db")
os.environ["RF_CLOUD_BACKUP_DIR"] = str(TMP_ROOT / "cloud-backup")
for _var in (
    "RF_ICLOUD_BACKUP_DIR",
    "RF_OLD_VAULT_DIR",
    "RF_ALLOWED_HOSTS",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "OLLAMA_URL",
    "RF_ASK_PROVIDER",
    "RF_OPENAI_MODEL",
    "RF_ANTHROPIC_MODEL",
    "RF_GEMINI_MODEL",
    "RF_OPENAI_MORE_MODELS",
    "RF_ANTHROPIC_MORE_MODELS",
    "RF_GEMINI_MORE_MODELS",
):
    os.environ.pop(_var, None)

# ---- Network guard: loopback only -------------------------------------------------
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_getaddrinfo = socket.getaddrinfo


def _check_address(sock: socket.socket, address: Any) -> None:
    if sock.family == getattr(socket, "AF_UNIX", None):
        return
    host = address[0] if isinstance(address, tuple) else address
    if host not in _LOOPBACK:
        raise RuntimeError(f"Network access is blocked in tests (tried {address!r}); stub the call instead.")


def _guarded_connect(self: socket.socket, address: Any) -> None:
    _check_address(self, address)
    return _real_connect(self, address)


def _guarded_connect_ex(self: socket.socket, address: Any) -> int:
    _check_address(self, address)
    return _real_connect_ex(self, address)


def _guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
    name = host.decode() if isinstance(host, bytes) else host
    if name not in _LOOPBACK and name is not None:
        raise RuntimeError(f"DNS lookup is blocked in tests (tried {name!r}); stub the call instead.")
    return _real_getaddrinfo(host, *args, **kwargs)


socket.socket.connect = _guarded_connect  # type: ignore[method-assign]
socket.socket.connect_ex = _guarded_connect_ex  # type: ignore[method-assign]
socket.getaddrinfo = _guarded_getaddrinfo  # type: ignore[assignment]

# ---- Never load the real ONNX model ------------------------------------------------
sys.modules["fastembed"] = None  # type: ignore[assignment]  # `import fastembed` now raises ImportError

import numpy as np  # noqa: E402

import backend.config as rf_config  # noqa: E402
import backend.db.embeddings as rf_embeddings  # noqa: E402


def _refuse(msg: str) -> None:
    pytest.exit(f"refusing to run tests: {msg}", returncode=2)


if Path(rf_config.ROOT_DIR).resolve() != TMP_ROOT:
    _refuse(f"ROOT_DIR is {rf_config.ROOT_DIR}, expected the temp dir {TMP_ROOT}")
for _name in ("DB_PATH", "PDF_DIR", "CONFIG_DIR", "BACKUP_DIR", "ICLOUD_BACKUP_DIR"):
    _p = Path(getattr(rf_config, _name)).resolve()
    if TMP_ROOT not in _p.parents:
        _refuse(f"{_name} resolves outside the temp dir: {_p}")


class FakeEmbedder:
    """Deterministic stand-in for fastembed.TextEmbedding (same API surface we use)."""

    def embed(self, texts: list[str], batch_size: int = 64) -> Iterator[np.ndarray]:
        for text in texts:
            seed = int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "little")
            yield np.random.default_rng(seed).standard_normal(rf_config.EMBED_DIM).astype(np.float32)


rf_embeddings._MODEL = FakeEmbedder()


def _no_network_lookup(*_args: Any, **_kwargs: Any) -> None:
    return None


@pytest.fixture(scope="session", autouse=True)
def _offline_stubs() -> Iterator[None]:
    """Stub metadata lookups everywhere they were imported by name."""
    import backend.api.main  # noqa: F401  (import the whole app graph first)
    import backend.ingest.sources as sources

    original = sources.lookup_metadata
    _no_network_lookup.__wrapped__ = original  # type: ignore[attr-defined]
    patched = []
    for mod in list(sys.modules.values()):
        if mod is not None and getattr(mod, "lookup_metadata", None) is original:
            mod.lookup_metadata = _no_network_lookup  # type: ignore[attr-defined]
            patched.append(mod)
    yield
    for mod in patched:
        mod.lookup_metadata = original  # type: ignore[attr-defined]


@pytest.fixture(scope="session", autouse=True)
def _cleanup_tmp_root() -> Iterator[None]:
    yield
    shutil.rmtree(TMP_ROOT, ignore_errors=True)


# ---- Shared fixtures ----------------------------------------------------------------
TEST_BASE_URL = "http://127.0.0.1:8766"


@pytest.fixture(scope="session")
def client() -> Iterator[Any]:
    from fastapi.testclient import TestClient

    from backend.api.main import app

    with TestClient(app, base_url=TEST_BASE_URL) as c:  # runs startup -> init_db() on the temp DB
        yield c


@pytest.fixture()
def db() -> Iterator[Any]:
    from backend.db.schema import get_conn

    conn = get_conn()
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture()
def make_paper(client: Any) -> Callable[..., dict[str, Any]]:
    """Create a paper through the normal ingest writer (never sets is_read)."""
    from backend.db.schema import get_conn
    from backend.ingest.writer import upsert_papers_batch

    def _make(**fields: Any) -> dict[str, Any]:
        token = uuid.uuid4().hex[:10]
        item = {
            "slug": f"test-paper-{token}",
            "title": f"Synthetic test paper {token}",
            "authors": "Ada Lovelace, Alan Turing",
            "venue": "Journal of Tests",
            "pub_date": "2026-01-15",
            "doi": f"10.5555/test.{token}",
            "abstract": "A synthetic abstract used only by the automated tests.",
        }
        item.update(fields)
        conn = get_conn()
        try:
            upsert_papers_batch(conn, [item])
            row = conn.execute("SELECT * FROM papers WHERE slug = ?", (item["slug"],)).fetchone()
            return dict(row)
        finally:
            conn.close()

    return _make


@pytest.fixture()
def make_pdf() -> Callable[..., bytes]:
    """Build a small PDF in memory; optionally with one highlight annotation (+ note)."""
    import pymupdf

    def _make(text: str = "Commonplace synthetic PDF body text.", highlight: str | None = None, note: str = "") -> bytes:
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 96), text, fontsize=11)
        if highlight:
            page.insert_text((72, 140), highlight, fontsize=11)
            quads = page.search_for(highlight, quads=True)
            assert quads, "highlight text not found on the synthetic page"
            annot = page.add_highlight_annot(quads)
            if note:
                annot.set_info(content=note)
            annot.update()
        data = doc.tobytes()
        doc.close()
        return data

    return _make
