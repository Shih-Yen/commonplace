"""init_db() stays additive and idempotent, and upgrades a v1.0.0 database in place."""
from __future__ import annotations

import ast
import re
import sqlite3
from pathlib import Path

import pytest

from backend.db.schema import get_conn, init_db

FIXTURE = Path(__file__).parent / "fixtures" / "schema_v1_0_0.sql"
SCHEMA_PY = Path(__file__).resolve().parents[1] / "backend" / "db" / "schema.py"


def _schema(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """{table: {columns}} for every ordinary table, plus index names under '<indexes>'."""
    out: dict[str, set[str]] = {}
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
        out[name] = {r[1] for r in conn.execute(f'PRAGMA table_info("{name}")')}
    out["<indexes>"] = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND name NOT LIKE 'sqlite_%'")
    }
    return out


def _fresh(tmp_path: Path, name: str = "fresh.db") -> sqlite3.Connection:
    return init_db(tmp_path / name)


def test_init_db_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "twice.db"
    conn = init_db(db_path)
    first = _schema(conn)
    conn.close()
    conn = init_db(db_path)  # must not raise or change anything
    second = _schema(conn)
    collections = conn.execute("SELECT COUNT(*) FROM collections").fetchone()[0]
    conn.close()
    assert first == second
    assert collections == 3  # seeded defaults are INSERT OR IGNORE, not duplicated


def _v1_database(tmp_path: Path) -> Path:
    db_path = tmp_path / "v1.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(FIXTURE.read_text())
    conn.execute(
        "INSERT INTO papers (slug, title, is_read, is_starred, user_notes, pdf_path) VALUES (?, ?, 1, 1, ?, ?)",
        ("legacy-paper", "A paper from v1.0.0", "my own notes", "pdfs/legacy-paper.pdf"),
    )
    pid = conn.execute("SELECT id FROM papers WHERE slug = 'legacy-paper'").fetchone()[0]
    conn.execute(
        "INSERT INTO paper_pdfs (paper_id, label, file_path, is_primary, annotations_text) VALUES (?, 'Main Paper', ?, 1, ?)",
        (pid, "pdfs/legacy-paper.pdf", "highlighted sentence"),
    )
    conn.execute("INSERT INTO inbox_items (url, title) VALUES ('https://example.org/x', 'queued')")
    conn.commit()
    conn.close()
    return db_path


def test_v1_0_0_database_upgrades_in_place(tmp_path: Path) -> None:
    db_path = _v1_database(tmp_path)
    old = sqlite3.connect(db_path)
    before = _schema(old)
    old.close()

    conn = init_db(db_path)
    after = _schema(conn)
    fresh_conn = _fresh(tmp_path)
    fresh = _schema(fresh_conn)
    fresh_conn.close()

    # Additive: nothing that existed in v1.0.0 disappears.
    for table, cols in before.items():
        assert table in after, f"table {table} was dropped"
        assert cols <= after[table], f"{table} lost columns {cols - after[table]}"
    # Complete: the upgraded DB has everything a fresh install has.
    for table, cols in fresh.items():
        assert table in after, f"upgrade did not create {table}"
        assert cols <= after[table], f"upgrade missed {table} columns {cols - after[table]}"

    # User data survives untouched, including the user's own read/star state.
    row = conn.execute("SELECT is_read, is_starred, user_notes FROM papers WHERE slug = 'legacy-paper'").fetchone()
    assert tuple(row) == (1, 1, "my own notes")
    pdf_rows = conn.execute("SELECT label, file_path, annotations_text FROM paper_pdfs").fetchall()
    assert [tuple(r) for r in pdf_rows] == [("Main Paper", "pdfs/legacy-paper.pdf", "highlighted sentence")]
    assert conn.execute("SELECT COUNT(*) FROM inbox_items").fetchone()[0] == 1
    conn.close()


def test_upgrade_is_idempotent_on_a_v1_database(tmp_path: Path) -> None:
    db_path = _v1_database(tmp_path)
    init_db(db_path).close()
    conn = init_db(db_path)
    assert conn.execute("SELECT COUNT(*) FROM paper_pdfs").fetchone()[0] == 1  # seeding stays INSERT OR IGNORE
    conn.close()


def _sql_literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


@pytest.mark.parametrize(
    "pattern",
    [r"\bDROP\s+(TABLE|INDEX|VIEW|TRIGGER|COLUMN)\b", r"\bRENAME\s+(TO|COLUMN)\b", r"\bALTER\s+TABLE\s+\w+\s+DROP\b"],
)
def test_schema_module_has_no_destructive_ddl(pattern: str) -> None:
    hits = [s.strip()[:80] for s in _sql_literals(SCHEMA_PY) if re.search(pattern, s, re.IGNORECASE)]
    assert not hits, f"init_db must stay additive; found destructive SQL: {hits}"


def test_added_columns_have_defaults() -> None:
    """Every ALTER TABLE ... ADD COLUMN in schema.py carries a DEFAULT so old rows stay valid."""
    source = SCHEMA_PY.read_text()
    ddls = re.findall(r'\(\s*"(\w+)"\s*,\s*"([^"]*)"\s*\)', source)
    assert ddls, "expected (column, ddl) migration tuples in schema.py"
    for col, ddl in ddls:
        if re.match(r"^(TEXT|INTEGER|REAL|BLOB)\b", ddl):
            assert "DEFAULT" in ddl.upper(), f"column {col} is added without a DEFAULT"


def test_test_db_is_isolated() -> None:
    conn = get_conn()
    (path,) = [r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"]
    conn.close()
    assert "rf-pytest-" in path
