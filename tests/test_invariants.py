"""Hard invariant: nothing sets ``is_read`` programmatically; only the user does.

(a) A static scan over every SQL string in ``backend/`` flags any write to
    ``is_read`` outside an explicit allowlist of user-driven handlers.
(b) Behavioral checks: ingest, PDF upload/replace/annotation sync, reader
    position saves, downloads and search leave ``is_read`` at 0; the user's own PATCH still works.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Callable

BACKEND = Path(__file__).resolve().parents[1] / "backend"

# (file relative to backend/, enclosing function or "*") allowed to write is_read.
ALLOWED_WRITERS = {
    ("api/main.py", "update_paper"),  # PATCH /api/papers/{slug}: the user's own toggle
    ("api/main.py", "update_digest"),  # PATCH /api/digests/{slug}: the user's own toggle
    ("migrate/import_vault.py", "*"),  # one-time import of read flags the user set in their old vault
}

_INSERT_RE = re.compile(
    r"\bINSERT\s+(?:OR\s+\w+\s+)?INTO\s+\w+\s*\(([^)]*)\)\s*VALUES\s*\(([^)]*)\)", re.IGNORECASE | re.DOTALL
)


def _writes_is_read(sql: str) -> bool:
    if not re.search(r"\bis_read\b", sql, re.IGNORECASE):
        return False
    if re.search(r"\bUPDATE\b.*\bSET\b.*\bis_read\s*=", sql, re.IGNORECASE | re.DOTALL):
        return True
    if re.fullmatch(r"\s*is_read\s*=\s*\?\s*,?\s*", sql, re.IGNORECASE):  # dynamic "SET" fragment
        return True
    if re.search(r"\bis_read\s*=\s*(excluded\.|MAX\s*\()", sql, re.IGNORECASE):  # ON CONFLICT upsert
        return True
    if re.search(r"\bINSERT\b", sql, re.IGNORECASE):
        m = _INSERT_RE.search(sql)
        if not m:
            return True  # can't prove it is safe
        cols = [c.strip().lower() for c in m.group(1).split(",")]
        vals = [v.strip() for v in m.group(2).split(",")]
        if "is_read" in cols:
            return len(cols) != len(vals) or vals[cols.index("is_read")] != "0"
    return False


class _Scanner(ast.NodeVisitor):
    def __init__(self) -> None:
        self.stack: list[str] = []
        self.hits: list[tuple[str, int, str]] = []

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = _visit_func
    visit_AsyncFunctionDef = _visit_func

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and _writes_is_read(node.value):
            self.hits.append((self.stack[0] if self.stack else "<module>", node.lineno, node.value.strip()[:70]))


def test_scanner_recognizes_writes_and_reads() -> None:
    assert _writes_is_read("UPDATE papers SET is_read = 1 WHERE id = ?")
    assert _writes_is_read("is_read = ?")
    assert _writes_is_read("ON CONFLICT(slug) DO UPDATE SET is_read=excluded.is_read")
    assert _writes_is_read("INSERT INTO papers (slug, is_read) VALUES (?, ?)")
    assert not _writes_is_read("INSERT INTO papers (slug, is_read) VALUES (?, 0)")
    assert not _writes_is_read("SELECT p.is_read FROM papers p WHERE p.is_read = ?")


def test_no_programmatic_is_read_writes() -> None:
    offenders = []
    for path in sorted(BACKEND.rglob("*.py")):
        rel = path.relative_to(BACKEND).as_posix()
        scanner = _Scanner()
        scanner.visit(ast.parse(path.read_text(), filename=str(path)))
        for func, line, snippet in scanner.hits:
            if (rel, func) in ALLOWED_WRITERS or (rel, "*") in ALLOWED_WRITERS:
                continue
            offenders.append(f"backend/{rel}:{line} in {func}(): {snippet!r}")
    assert not offenders, "is_read may only be set by the user:\n" + "\n".join(offenders)


def test_allowlisted_writers_still_exist() -> None:
    """Keep the allowlist honest: a renamed handler must be re-reviewed, not silently allowed."""
    for rel, func in ALLOWED_WRITERS:
        source = (BACKEND / rel).read_text()
        if func != "*":
            assert re.search(rf"^def {func}\(", source, re.MULTILINE), f"{rel}:{func} no longer exists"


def _is_read(db: Any, slug: str) -> int:
    return db.execute("SELECT is_read FROM papers WHERE slug = ?", (slug,)).fetchone()[0]


def test_ingest_and_pdf_flows_never_mark_read(
    client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], make_pdf: Callable[..., bytes]
) -> None:
    paper = make_paper()
    slug = paper["slug"]
    assert paper["is_read"] == 0

    up = client.post(f"/api/papers/{slug}/pdf", files={"file": ("main.pdf", make_pdf(), "application/pdf")})
    assert up.status_code == 200, up.text
    pdf_id = up.json()["id"]
    supp = client.post(f"/api/papers/{slug}/pdf", files={"file": ("supp.pdf", make_pdf("Supplement"), "application/pdf")})
    assert supp.status_code == 200, supp.text
    replaced = client.post(
        f"/api/papers/{slug}/pdf",
        data={"replace_pdf_id": str(pdf_id), "skip_figures": "1"},
        files={"file": ("main.pdf", make_pdf(highlight="Invariant highlight", note="n"), "application/pdf")},
    )
    assert replaced.status_code == 200, replaced.text
    assert client.post(f"/api/papers/{slug}/pdfs/{pdf_id}/sync-annotations").status_code == 200
    assert client.put(f"/api/papers/{slug}/pdfs/{pdf_id}/position", json={"page": 3}).status_code == 200
    assert client.get(f"/api/papers/{slug}/pdfs/{pdf_id}/download").status_code == 200
    assert client.get(f"/api/papers/{slug}").status_code == 200
    assert client.get("/api/papers", params={"q": "Invariant highlight", "mode": "keyword"}).status_code == 200

    # Browser-extension direct import must also leave is_read at 0.
    ext_imp = client.post(
        "/api/ext/v1/import",
        json={
            "request_id": "inv-ext-import-0001",
            "metadata": {
                "title": "Invariant browser import paper",
                "authors": "Grace Hopper, Ada Lovelace",
                "venue": "Nature",
                "pub_date": "2026-06-01",
                "doi": "10.5555/inv.ext.0001",
            },
            "topic_slugs": [],
            "queue_deep_read": False,
            "source_url": "https://www.nature.com/articles/inv0001?token=secret",
        },
    )
    assert ext_imp.status_code == 200, ext_imp.text
    assert ext_imp.json()["status"] == "created"
    assert _is_read(db, ext_imp.json()["slug"]) == 0

    # Re-ingesting the same paper (dedup/update path) must not flip it either.
    make_paper(slug=slug, title=paper["title"], doi=paper["doi"])
    assert _is_read(db, slug) == 0


def test_user_patch_is_the_way_to_mark_read(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    slug = make_paper()["slug"]
    assert client.patch(f"/api/papers/{slug}", json={"is_read": True}).status_code == 200
    assert _is_read(db, slug) == 1
    # A later automated re-ingest keeps the user's choice.
    make_paper(slug=slug, title="Synthetic test paper (updated)")
    assert _is_read(db, slug) == 1
