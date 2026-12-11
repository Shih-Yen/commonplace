"""Fielded ("EndNote-style") advanced search for Search & Library.

A query is a list of rows, each ``{"op": "and" | "or" | "not", "field": <field>, "value": <text>}``.
Rows combine left to right, like EndNote: ``row1 AND row2 OR row3 NOT row4`` means
``((row1 AND row2) OR row3) AND NOT row4``. The first row's op is ignored unless it is ``not``.

Text fields match case-insensitively. A value's words must all appear in the field (in any order);
put a phrase in double quotes to match it as written. ``year`` takes ``2021``, ``2019-2023``,
``>=2020``, ``<2015``, ``2020-`` or ``-2015``.

The rows travel as JSON in the ``adv`` filter, so the library list, hybrid search, Ask, citation
export and the synthesis packet all honor them (``backend/db/search.py::_paper_filter_sql``).
"""
from __future__ import annotations

import json
import re
from typing import Any

FIELD_LABELS: dict[str, str] = {
    "any": "Any field",
    "title": "Title",
    "author": "Author",
    "affiliation": "Affiliation",
    "venue": "Venue",
    "year": "Year",
    "abstract": "Abstract",
    "deep_read": "Deep-read notes",
    "notes": "Notes & highlights",
    "dataset": "Dataset",
    "identifier": "DOI / arXiv / PMID",
}

_COLUMNS: dict[str, list[str]] = {
    "title": ["p.title"],
    "author": ["p.authors", "p.senior_author"],
    "affiliation": ["p.affiliation"],
    "venue": ["p.venue"],
    "abstract": ["p.abstract"],
    "deep_read": [
        "p.summary",
        "p.key_claims_json",
        "p.methods",
        "p.results",
        "p.limitations",
        "p.key_takeaway",
        "p.lemma",
        "p.plan_implication",
        "p.body_md",
    ],
    "notes": ["p.user_notes"],
    "dataset": ["p.datasets_json"],
    "identifier": ["p.doi", "p.arxiv_id", "p.biorxiv_id", "p.pmid", "p.pmcid", "p.url"],
}
_COLUMNS["any"] = [
    col
    for key in ("title", "author", "affiliation", "venue", "abstract", "deep_read", "notes", "dataset", "identifier")
    for col in _COLUMNS[key]
] + ["p.tags_json"]

# PDF highlights and their comments live on the attachments, not on the paper row.
_ANNOTATIONS_SQL = (
    "EXISTS (SELECT 1 FROM paper_pdfs adv_pdf WHERE adv_pdf.paper_id = p.id "
    "AND COALESCE(adv_pdf.annotations_text, '') LIKE ? ESCAPE '\\')"
)
_WITH_ANNOTATIONS = {"notes", "any"}

MAX_ROWS = 12
MAX_VALUE_CHARS = 200
_ID_PREFIX = re.compile(r"^(https?://(dx\.)?doi\.org/|doi:\s*|arxiv:\s*|pmid:\s*|pmcid:\s*)", re.I)


class AdvancedQueryError(ValueError):
    """The advanced query cannot be run; the message is shown to the user."""


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _terms(value: str) -> list[str]:
    """Words of a value; a double-quoted phrase stays one term."""
    out: list[str] = []
    for quoted, word in re.findall(r'"([^"]+)"|(\S+)', value):
        term = (quoted or word).strip().strip('"')
        if term:
            out.append(term)
    return out


def _year_bounds(value: str) -> tuple[int | None, int | None]:
    v = value.strip().replace("–", "-").replace("—", "-")
    if m := re.fullmatch(r"(\d{4})", v):
        return int(m[1]), int(m[1])
    if m := re.fullmatch(r"(\d{4})\s*(?:-|\.\.|to)\s*(\d{4})", v):
        lo, hi = sorted((int(m[1]), int(m[2])))
        return lo, hi
    if m := re.fullmatch(r"(>=|<=|>|<)\s*(\d{4})", v):
        y = int(m[2])
        return {">=": (y, None), ">": (y + 1, None), "<=": (None, y), "<": (None, y - 1)}[m[1]]
    if m := re.fullmatch(r"(\d{4})\s*(?:-|\.\.)", v):
        return int(m[1]), None
    if m := re.fullmatch(r"(?:-|\.\.)\s*(\d{4})", v):
        return None, int(m[1])
    raise AdvancedQueryError(f'Year must look like 2021, 2019-2023, >=2020 or <2015 (got "{value.strip()}").')


def parse_advanced(raw: Any) -> list[dict[str, str]]:
    """Validate rows from the ``adv`` filter (a JSON string or a list). Empty rows are dropped."""
    if raw in (None, "", []):
        return []
    rows = raw
    if isinstance(raw, str):
        try:
            rows = json.loads(raw)
        except json.JSONDecodeError as e:
            raise AdvancedQueryError("The advanced search could not be read (bad JSON).") from e
    if not isinstance(rows, list):
        raise AdvancedQueryError("The advanced search must be a list of rows.")
    out: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise AdvancedQueryError("Each advanced search row must be an object.")
        value = str(row.get("value") or "").strip()
        if not value:
            continue
        field = str(row.get("field") or "any").strip().lower()
        if field not in FIELD_LABELS:
            raise AdvancedQueryError(f'Unknown search field "{field}".')
        op = str(row.get("op") or "and").strip().lower()
        if op not in ("and", "or", "not"):
            raise AdvancedQueryError(f'Rows combine with AND, OR or NOT (got "{op}").')
        if len(value) > MAX_VALUE_CHARS:
            raise AdvancedQueryError(f"Search values are limited to {MAX_VALUE_CHARS} characters.")
        if field == "year":
            _year_bounds(value)  # validate early so the message names the bad row
        out.append({"op": op, "field": field, "value": value})
    if len(out) > MAX_ROWS:
        raise AdvancedQueryError(f"Advanced search takes at most {MAX_ROWS} rows.")
    return out


def _row_sql(row: dict[str, str]) -> tuple[str, list[Any]]:
    field, value = row["field"], row["value"]
    if field == "year":
        lo, hi = _year_bounds(value)
        year = "CAST(substr(p.pub_date, 1, 4) AS INTEGER)"
        parts = ["COALESCE(p.pub_date, '') GLOB '[0-9][0-9][0-9][0-9]*'"]
        params: list[Any] = []
        if lo is not None:
            parts.append(f"{year} >= ?")
            params.append(lo)
        if hi is not None:
            parts.append(f"{year} <= ?")
            params.append(hi)
        return " AND ".join(parts), params

    terms = _terms(value)
    if field == "identifier":
        terms = [_ID_PREFIX.sub("", t) for t in terms]
        terms = [t for t in terms if t]
    if not terms:
        return "1=1", []
    columns = _COLUMNS[field]
    term_sql: list[str] = []
    params = []
    for term in terms:
        pat = _like(term)
        ors = [f"COALESCE({c}, '') LIKE ? ESCAPE '\\'" for c in columns]
        params.extend([pat] * len(columns))
        if field in _WITH_ANNOTATIONS:
            ors.append(_ANNOTATIONS_SQL)
            params.append(pat)
        term_sql.append("(" + " OR ".join(ors) + ")")
    return " AND ".join(term_sql), params


def advanced_sql(rows: list[dict[str, str]]) -> tuple[str, list[Any]]:
    """SQL (over ``papers p``) for parsed rows, combined left to right. ``("", [])`` when empty."""
    expr = ""
    params: list[Any] = []
    for row in rows:
        sql, ps = _row_sql(row)
        if not expr:
            expr = f"NOT ({sql})" if row["op"] == "not" else f"({sql})"
        elif row["op"] == "or":
            expr = f"({expr} OR ({sql}))"
        elif row["op"] == "not":
            expr = f"({expr} AND NOT ({sql}))"
        else:
            expr = f"({expr} AND ({sql}))"
        params.extend(ps)
    return expr, params


def describe_advanced(rows: list[dict[str, str]]) -> str:
    """Human-readable form, e.g. ``Author: mahmood AND Year: 2020-2024``."""
    parts: list[str] = []
    for i, row in enumerate(rows):
        text = f"{FIELD_LABELS[row['field']]}: {row['value']}"
        if i == 0:
            parts.append(f"NOT {text}" if row["op"] == "not" else text)
        else:
            parts.append(f"{row['op'].upper()} {text}")
    return " ".join(parts)
