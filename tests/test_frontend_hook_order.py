"""React hooks must run in the same order on every render.

A hook placed after a component's early `return null` runs only on some renders: React then
throws "Rendered more hooks than during the previous render" and the whole app goes blank.
This happened once in PaperModal (a hook after `if (!slug) return null`), so check every
component for it.
"""
from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "frontend" / "src"
EARLY_RETURN = re.compile(r"^  if \(.*\) return (null|<)")
HOOK_CALL = re.compile(r"^  (const |let )?[^/]*\buse[A-Z]\w*\(")


def test_no_hook_after_an_early_return() -> None:
    problems: list[str] = []
    for path in sorted(SRC.rglob("*.tsx")):
        early_at: int | None = None
        for no, line in enumerate(path.read_text().splitlines(), start=1):
            if line.startswith("}"):  # end of a top-level component or function
                early_at = None
            elif EARLY_RETURN.match(line):
                early_at = early_at or no
            elif early_at and HOOK_CALL.match(line):
                problems.append(f"{path.relative_to(SRC)}:{no} hook after the early return on line {early_at}")
    assert not problems, "\n".join(problems)
