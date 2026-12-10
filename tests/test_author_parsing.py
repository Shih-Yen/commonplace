"""``_parse_author_list``: stored author strings -> (given, family) tuples.

The library's author strings are hand-written and often carry notes:
affiliations, author counts, "last: …" senior authors. Those notes must not
become authors, and the first author must stay first (cite keys depend on it).
"""
from __future__ import annotations

import pytest

from backend.api.helpers import _make_cite_key, _parse_author_list, export_ris


@pytest.mark.parametrize(
    ("authors", "expected"),
    [
        # Plain lists
        ("Zoë Müller, Alan Turing", [("Zoë", "Müller"), ("Alan", "Turing")]),
        ("A. Smith; B. Jones", [("A.", "Smith"), ("B.", "Jones")]),
        ("Plato", [("", "Plato")]),
        ("", []),
        ("   ", []),
        # Ellipses and et al.
        ("Shuying Li, Maxwell Malamut, … Lei Tian", [("Shuying", "Li"), ("Maxwell", "Malamut"), ("Lei", "Tian")]),
        ("Ada Lovelace, ..., Grace Hopper", [("Ada", "Lovelace"), ("Grace", "Hopper")]),
        ("Ada Lovelace et al.", [("Ada", "Lovelace")]),
        ("Ada Lovelace, Grace Hopper, et al.", [("Ada", "Lovelace"), ("Grace", "Hopper")]),
        ("Xupeng Chen and colleagues (7 co-authors)", [("Xupeng", "Chen")]),
        # "Family, Initials" format
        ("Hu, Y.; Wang, J.; Zheng, K.", [("Y.", "Hu"), ("J.", "Wang"), ("K.", "Zheng")]),
        ("Eadie, A.L., Lynch, H.F., Scheinerman, N. et al.", [("A.L.", "Eadie"), ("H.F.", "Lynch"), ("N.", "Scheinerman")]),
        ("Smith, J., Jones, K.", [("J.", "Smith"), ("K.", "Jones")]),
        # Initials-first lists are left alone
        ("S Cohen, LA Friedman", [("S", "Cohen"), ("LA", "Friedman")]),
    ],
)
def test_plain_author_lists(authors: str, expected: list[tuple[str, str]]) -> None:
    assert _parse_author_list(authors) == expected


@pytest.mark.parametrize(
    ("authors", "expected"),
    [
        (
            "Jingyun Chen et al. (Lequan Yu, HKU; Yongbing Zhang, HIT Shenzhen)",
            [("Jingyun", "Chen")],
        ),
        ("Shengyuan Liu et al. (last: Yixuan Yuan)", [("Shengyuan", "Liu")]),
        ("Wenhao Zhang et al. (Merck / UVA), Sheng Li", [("Wenhao", "Zhang"), ("Sheng", "Li")]),
        (
            "Hao Liu (HKUST-GZ), Marinka Zitnik (Harvard), Yong Li (Tsinghua)",
            [("Hao", "Liu"), ("Marinka", "Zitnik"), ("Yong", "Li")],
        ),
        (
            "Fan Ma, Mauro Giuffrè, Donald Wright, ... (15 authors, Yale)",
            [("Fan", "Ma"), ("Mauro", "Giuffrè"), ("Donald", "Wright")],
        ),
        # Parenthetical inside a name
        ("Xiue (Sue) Liu, Xiaomei Han", [("Xiue", "Liu"), ("Xiaomei", "Han")]),
        # Nested and unclosed groups
        ("Ada Lovelace (Analytical (Engine) Society), Grace Hopper", [("Ada", "Lovelace"), ("Grace", "Hopper")]),
        ("Ada Lovelace, Grace Hopper (Yale, Navy", [("Ada", "Lovelace"), ("Grace", "Hopper")]),
        ("Ada Lovelace [Analytical Society], Grace Hopper", [("Ada", "Lovelace"), ("Grace", "Hopper")]),
        # Notes only: no authors at all
        ("(bioRxiv preprint — author list pending full retrieval)", []),
        # Trailing commentary after a spaced dash or middle dot
        (
            "Steffen Eger (UT Nuremberg), Yong Cao, …, Tristan Miller — 14 authors, 9 institutions",
            [("Steffen", "Eger"), ("Yong", "Cao"), ("Tristan", "Miller")],
        ),
        ("S. Maddox, M. Mackiewicz (UEA) · ADNI + AIBL", [("S.", "Maddox"), ("M.", "Mackiewicz")]),
        # Hyphenated names survive the dash rule
        ("Seyedeh-Rezvan Farahibozorg, Jean–Luc Picard", [("Seyedeh-Rezvan", "Farahibozorg"), ("Jean–Luc", "Picard")]),
        # Co-first markers
        ("Jingyi Ren*, Ante Wang†, Yang Liu", [("Jingyi", "Ren"), ("Ante", "Wang"), ("Yang", "Liu")]),
        (
            "Dai, B.; Yan, Y.; Wang, Z.; et al. (26 authors; corresponding: Zhichao Yuan, Bin-Zhi Qian)",
            [("B.", "Dai"), ("Y.", "Yan"), ("Z.", "Wang")],
        ),
    ],
)
def test_parenthetical_notes_are_not_authors(authors: str, expected: list[tuple[str, str]]) -> None:
    assert _parse_author_list(authors) == expected


def _paper(**kw: str) -> dict[str, str | None]:
    base: dict[str, str | None] = {
        "authors": "",
        "title": "Brain age estimation",
        "pub_date": "2026-03-01",
        "date_added": "2026-03-02",
        "venue": "Nature Medicine",
        "arxiv_id": None,
        "doi": None,
        "url": None,
        "summary": "",
        "pmid": None,
    }
    base.update(kw)
    return base


def test_cite_key_uses_first_author_not_affiliation() -> None:
    p = _paper(authors="Jingyun Chen et al. (Lequan Yu, HKU; Yongbing Zhang, HIT Shenzhen)")
    assert _make_cite_key(p) == "chen2026brain"


def test_cite_key_falls_back_when_only_notes() -> None:
    p = _paper(authors="(bioRxiv preprint — author list pending full retrieval)")
    assert _make_cite_key(p) == "paper2026brain"


def test_ris_authors_drop_affiliations() -> None:
    p = _paper(authors="Wenhao Zhang et al. (Merck / UVA), Sheng Li")
    au_lines = [ln for ln in export_ris([p]).split("\r\n") if ln.startswith("AU  - ")]
    assert au_lines == ["AU  - Zhang, Wenhao", "AU  - Li, Sheng"]
