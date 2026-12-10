"""Server-side normalization, boilerplate checks, and URL sanitization for browser imports."""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>)\]]+)", re.I)
_ARXIV_RE = re.compile(r"(?:arxiv[:\s/]+|abs/|pdf/)?(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
_PMID_RE = re.compile(r"(?:pubmed\.ncbi\.nlm\.nih\.gov/|pmid[:\s]*)?(\d{4,10})\b", re.I)
_PMCID_RE = re.compile(r"\b(PMC\d{4,10})\b", re.I)
_BIORXIV_RE = re.compile(r"(10\.1101/(?:\d{4}\.\d{2}\.\d{2}\.\d+|\d{6,}))", re.I)

_BOILERPLATE_EXACT = frozenset(
    {
        "sign in",
        "signin",
        "log in",
        "login",
        "access denied",
        "404",
        "403",
        "not found",
        "page not found",
        "just a moment",
        "attention required",
        "author information",
        "full text",
        "pdf",
        "download",
        "download pdf",
        "untitled",
        "untitled document",
        "pubmed",
        "arxiv",
        "nature",
        "sciencedirect",
        "springer",
        "springerlink",
        "wiley",
        "wiley online library",
        "redirecting",
        "loading",
    }
)

_PRESIGNED_KEYS = frozenset({"policy", "key-pair-id", "awsaccesskeyid", "googleaccessid"})
_DROP_QUERY_KEYS = frozenset(
    {
        "token",
        "sig",
        "signature",
        "key",
        "api_key",
        "apikey",
        "session",
        "sid",
        "auth",
        "expires",
        "exp",
        "ticket",
        "access_token",
        "id_token",
        "policy",
        "key-pair-id",
        "awsaccesskeyid",
        "googleaccessid",
    }
)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})


def clean_doi(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.I)
    s = re.sub(r"^doi:\s*", "", s, flags=re.I)
    m = _DOI_RE.search(s)
    return m.group(1).rstrip(".,;:") if m else ""


def clean_arxiv(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    m = _ARXIV_RE.search(s)
    return m.group(1) if m else ""


def clean_pmid(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"^pmid:\s*", "", s, flags=re.I)
    if s.isdigit() and 4 <= len(s) <= 10:
        return s
    m = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d{4,10})\b", s, re.I)
    return m.group(1) if m else ""


def clean_pmcid(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    m = _PMCID_RE.search(s)
    return m.group(1).upper() if m else ""


def clean_biorxiv(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    m = _BIORXIV_RE.search(s)
    return m.group(1).rstrip(".,;:") if m else ""


def normalize_identifiers(raw: dict[str, Any] | None, fallback_url: str = "") -> dict[str, str]:
    """Re-validate candidate identifiers server-side; trusts nothing unvalidated from the client."""
    data = raw or {}
    doi = clean_doi(str(data.get("doi") or ""))
    arxiv_id = clean_arxiv(str(data.get("arxiv_id") or ""))
    pmid = clean_pmid(str(data.get("pmid") or ""))
    pmcid = clean_pmcid(str(data.get("pmcid") or ""))
    biorxiv_id = clean_biorxiv(str(data.get("biorxiv_id") or ""))

    if fallback_url:
        if not doi:
            doi = clean_doi(fallback_url)
        if not arxiv_id and "arxiv.org" in fallback_url.lower():
            arxiv_id = clean_arxiv(fallback_url)
        if not pmid:
            pmid = clean_pmid(fallback_url)
        if not pmcid:
            pmcid = clean_pmcid(fallback_url)
        if not biorxiv_id and ("biorxiv" in fallback_url.lower() or "medrxiv" in fallback_url.lower()):
            biorxiv_id = clean_biorxiv(fallback_url)

    if not biorxiv_id and doi.startswith("10.1101/"):
        biorxiv_id = clean_biorxiv(doi)
    if not arxiv_id and doi.lower().startswith("10.48550/arxiv."):
        arxiv_id = clean_arxiv(doi.split("arXiv.", 1)[-1])

    return {
        "doi": doi,
        "arxiv_id": arxiv_id,
        "pmid": pmid,
        "pmcid": pmcid,
        "biorxiv_id": biorxiv_id,
    }


def title_key(title: str) -> str:
    """Normalized comparison key: NFKC + casefold + punctuation removed + single spaces."""
    s = unicodedata.normalize("NFKC", title or "").casefold()
    s = re.sub(r"[^a-z0-9\u00c0-\uffff]+", " ", s, flags=re.UNICODE)
    return " ".join(s.split())


def is_boilerplate_title(title: str) -> bool:
    """Reject empty, login/interstitial, raw URL/DOI, or filename-only strings."""
    s = " ".join((title or "").split()).strip()
    if len(s) < 6:
        return True
    low = s.casefold()
    if low in _BOILERPLATE_EXACT:
        return True
    if any(low.startswith(prefix) for prefix in ("sign in", "log in", "access denied", "just a moment", "404 ")):
        return True
    if re.match(r"^https?://", s, re.I):
        return True
    if re.match(r"^10\.\d{4,9}/\S+$", s):
        return True
    if re.match(r"^[\w.\-]+\.pdf$", s, re.I):
        return True
    return len(title_key(s)) < 6


def titles_agree(a: str, b: str) -> bool:
    """True when two titles match up to punctuation, subtitles, or minor truncation."""
    ka, kb = title_key(a), title_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    short, long = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    if len(short) >= 25 and short in long:
        return True
    return difflib.SequenceMatcher(None, ka, kb).ratio() >= 0.82


def sanitize_source_url(url: str) -> str:
    """Strip ephemeral tokens/signatures and reject pre-signed or non-http(s) URLs."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    host = (parsed.hostname or "").lower()
    if not host or host in _LOOPBACK_HOSTS:
        return ""

    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    keys_lower = {k.lower() for k, _ in pairs}
    if any(k.startswith("x-amz-") or k in _PRESIGNED_KEYS for k in keys_lower):
        return ""
    if "signature" in keys_lower and ("expires" in keys_lower or "exp" in keys_lower):
        return ""

    kept = [(k, v) for k, v in pairs if k.lower() not in _DROP_QUERY_KEYS and not k.lower().startswith("x-amz-")]
    clean_query = urlencode(kept, doseq=True)
    return urlunparse((parsed.scheme.lower(), parsed.netloc, parsed.path, "", clean_query, ""))
