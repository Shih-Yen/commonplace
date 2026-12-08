"""Deterministic venue-tier classification, OpenAlex author provenance, and GitHub Potemkin-repo verification."""
from __future__ import annotations

import os
import re
from typing import Any

import httpx
from dotenv import load_dotenv

from backend.config import ROOT_DIR

load_dotenv(ROOT_DIR / ".env")

TIER1_PATTERNS = re.compile(
    r"\b("
    r"nature(?: medicine| methods| biomedical engineering| communications| machine intelligence| biotechnology| genetics| neuroscience| cancer| aging| review[s]?| computational science)?|"
    r"science(?: translational medicine| advances| immunology)?|"
    r"cell(?: systems| reports medicine| genomics)?|"
    r"new england journal of medicine|nejm(?: ai)?|"
    r"(?:the )?lancet(?: digital health| oncology| neurology| eclinicalmedicine)?|"
    r"jama(?: oncology| neurology| network open| internal medicine)?|"
    r"bmj|annals of internal medicine|"
    r"npj digital medicine|npj precision oncology|npj artificial intelligence|"
    r"medical image analysis|ieee transactions on medical imaging|ieee tmi|"
    r"radiology(?!:)|brain\b|annals of neurology|acta neuropathologica|"
    r"journal of clinical oncology|annals of oncology|cancer cell|cancer discovery|"
    r"neurips|icml|iclr|cvpr|iccv|eccv|miccai|aaai|kdd|acl|emnlp|eacl|ml4h|acm facct"
    r")\b",
    re.I,
)

CAUTION_PATTERNS = re.compile(
    r"\b("
    r"scientific reports|cureus|heliyon|plos one|mdpi|frontiers in|hindawi|"
    r"ijraset|international journal for research in applied science|"
    r"cancers\b|diagnostics\b|applied sciences|sensors\b|biomedicines|jcm\b|journal of clinical medicine"
    r")\b",
    re.I,
)

PREPRINT_PATTERNS = re.compile(
    r"\b(arxiv|biorxiv|medrxiv|research square|ssrn|techrxiv|chemrxiv|authorea|osf preprints|preprints\.org|zenodo)\b",
    re.I,
)

NON_STANDARD_PREPRINT = re.compile(r"\b(research square|ssrn|techrxiv|authorea|osf|preprints\.org|zenodo)\b", re.I)

CAUTION_DOI_PREFIXES = ("10.3390/", "10.3389/", "10.1155/", "10.20944/", "10.7759/", "10.1038/s41598-")

CODE_EXTS = (".py", ".ipynb", ".r", ".cpp", ".cc", ".c", ".cu", ".rs", ".jl", ".m", ".sh", ".ts", ".js")
CODE_DIRS = {"src", "code", "models", "model", "scripts", "lib", "pkg", "train", "eval", "experiments", "notebooks"}


def _clean_institution_name(name: str) -> str:
    """Trim redundant trailing country qualifiers like 'Meta (United States)' -> 'Meta'."""
    s = (name or "").strip()
    if not s:
        return ""
    s = re.sub(
        r"\s*\((?:United States|United Kingdom|Germany|France|Switzerland|Canada|China|Netherlands|Japan|Australia|Singapore|South Korea|Italy|Spain|Sweden|Israel)\)\s*$",
        "",
        s,
        flags=re.I,
    )
    return s.strip()


def format_authors_preserving_last(names: list[str], max_full: int = 8) -> str:
    """Format author list without ever truncating away the last (senior) author."""
    clean = [n.strip() for n in names if n and n.strip()]
    if not clean:
        return ""
    if len(clean) <= max_full:
        return ", ".join(clean)
    return ", ".join(clean[:6]) + ", …, " + clean[-1]


def extract_author_lab_metadata(authorships: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Extract clean authors string, corresponding/last PI, role, and primary affiliation from OpenAlex authorships."""
    auths = authorships or []
    names: list[str] = []
    corr_names: list[str] = []
    corr_insts: list[str] = []
    last_insts: list[str] = []

    for a in auths:
        nm = ((a.get("author") or {}).get("display_name") or "").strip()
        if not nm:
            continue
        names.append(nm)
        insts = [_clean_institution_name(i.get("display_name") or "") for i in (a.get("institutions") or [])]
        insts = [i for i in insts if i]
        if a.get("is_corresponding"):
            corr_names.append(nm)
            for ins in insts:
                if ins not in corr_insts:
                    corr_insts.append(ins)

    for a in reversed(auths[-2:]):
        for i in a.get("institutions") or []:
            ins = _clean_institution_name(i.get("display_name") or "")
            if ins and ins not in last_insts:
                last_insts.append(ins)

    if corr_names:
        # Prefer up to 2 corresponding authors (ordered last-most first if >2 so senior PIs stay visible)
        picked = corr_names[-2:] if len(corr_names) > 2 else corr_names
        senior_author = ", ".join(picked)
        senior_role = "corresponding"
        affiliation = corr_insts[0] if corr_insts else (last_insts[0] if last_insts else "")
    elif names:
        senior_author = names[-1]
        senior_role = "last"
        affiliation = last_insts[0] if last_insts else ""
    else:
        senior_author = ""
        senior_role = ""
        affiliation = ""

    return {
        "authors": format_authors_preserving_last(names),
        "author_list": names,
        "senior_author": senior_author,
        "senior_author_role": senior_role,
        "affiliation": affiliation,
        "last_institutions": list(dict.fromkeys(corr_insts + last_insts)),
    }


def infer_senior_from_authors_str(authors: str) -> tuple[str, str]:
    """Fallback senior author extraction when OpenAlex authorships aren't available.

    Never returns a middle author if the string was truncated with 'et al.'.
    """
    s = (authors or "").strip()
    if not s or re.search(r"\bet\s+al\.?\s*$", s, re.I):
        return "", ""
    parts = [p.strip() for p in re.split(r"[,;]", s) if p.strip() and p.strip() not in {"…", "..."}]
    if not parts:
        return "", ""
    return parts[-1], "last"

TOP_INSTITUTIONS_RE = re.compile(
    r"\b("
    r"massachusetts institute of technology|\bmit\b|stanford|harvard|university of california|uc berkeley|ucsf|ucla|ucsd|"
    r"new york university|\bnyu\b|courant institute|brown university|rice university|carnegie mellon|\bcmu\b|princeton|columbia university|cornell|yale|johns hopkins|"
    r"university of pennsylvania|university of washington|university of michigan|university of chicago|caltech|california institute|"
    r"university of oxford|university of cambridge|eth zurich|epfl|imperial college|university college london|\bucl\b|"
    r"university of toronto|mcgill|universit[eé] de montr[eé]al|mila|max planck|technical university of munich|tum\b|"
    r"tsinghua|peking university|national university of singapore|university of tokyo|"
    r"massachusetts general|brigham and women|dana-farber|memorial sloan kettering|mayo clinic|broad institute|nih\b|"
    r"deepmind|google research|meta\b|meta ai|fair\b|microsoft research|anthropic|openai|allen institute|nvidia|apple|"
    r"rwth aachen|charit[eé]|karolinska|university of wisconsin"
    r")\b",
    re.I,
)

ACCEPTED_TOP_VENUE_RE = re.compile(
    r"\b(?:accepted|published|appear(?:s|ing)?|oral|spotlight)\s+(?:at|to|in|by)\s+"
    r"(?:neurips|icml|iclr|cvpr|iccv|eccv|miccai|aaai|acl|emnlp|kdd|ml4h|nature|science|cell|nejm|lancet|jama|radiology|medical image analysis|ieee tmi)\b",
    re.I,
)


def classify_venue_tier(
    venue: str = "",
    doi: str = "",
    arxiv_id: str = "",
    biorxiv_id: str = "",
    is_non_paper: bool = False,
) -> dict[str, Any]:
    """Return deterministic source_type ('peer_reviewed' | 'preprint' | 'caution_venue' | 'news') and venue_tier."""
    if is_non_paper:
        return {"source_type": "news", "venue_tier": 0, "venue_label": "News / Policy"}

    v = (venue or "").strip()
    d = (doi or "").lower().replace("https://doi.org/", "").strip()

    # 1. Caution / Red-Flag venues first (takes precedence over generic peer-reviewed)
    if CAUTION_PATTERNS.search(v) or any(d.startswith(p) for p in CAUTION_DOI_PREFIXES):
        return {"source_type": "caution_venue", "venue_tier": 3, "venue_label": "Caution Venue"}

    # 2. Tier-1 Flagship Peer-Reviewed (including accepted top conferences even if also on arXiv)
    if TIER1_PATTERNS.search(v) and not re.search(r"under review|submitted to|workshop", v, re.I):
        return {"source_type": "peer_reviewed", "venue_tier": 1, "venue_label": "Peer-Reviewed"}

    # 3. Preprints (arXiv, bioRxiv, medRxiv, Research Square, workshops)
    if PREPRINT_PATTERNS.search(v) or re.search(r"\b(preprint|under review|workshop)\b", v, re.I):
        non_std = bool(NON_STANDARD_PREPRINT.search(v))
        return {
            "source_type": "preprint",
            "venue_tier": 0,
            "non_standard_server": non_std,
            "venue_label": "Preprint",
        }

    if not v and (arxiv_id or biorxiv_id or d.startswith("10.48550/arxiv.") or d.startswith("10.1101/") or d.startswith("10.64898/")):
        return {"source_type": "preprint", "venue_tier": 0, "venue_label": "Preprint"}

    if v:
        return {"source_type": "peer_reviewed", "venue_tier": 2, "venue_label": "Peer-Reviewed"}

    return {"source_type": "preprint", "venue_tier": 0, "venue_label": "Preprint"}


def verify_github_repo(url: str) -> dict[str, Any]:
    """Check whether a claimed GitHub repo actually holds code vs. being empty/docs-only (Potemkin repo)."""
    m = re.search(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", url or "")
    if not m:
        return {"checked": False}
    owner, repo = m.group(1), m.group(2).rstrip("/.,);")
    if repo.endswith(".git"):
        repo = repo[:-4]
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "commonplace/2.0"}
    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    if gh_token:
        headers["Authorization"] = f"Bearer {gh_token}"

    try:
        with httpx.Client(timeout=6.0) as client:
            r = client.get(f"https://api.github.com/repos/{owner}/{repo}", headers=headers)
            if r.status_code == 404:
                return {"checked": True, "repo": f"{owner}/{repo}", "exists": False, "potemkin": True, "note": "404 repo not found"}
            if r.status_code != 200:
                return {"checked": False, "repo": f"{owner}/{repo}", "note": f"HTTP {r.status_code}"}
            meta = r.json()
            rc = client.get(f"https://api.github.com/repos/{owner}/{repo}/contents", headers=headers)
            entries = rc.json() if rc.status_code == 200 and isinstance(rc.json(), list) else []
            names = [e.get("name", "") for e in entries]
            has_code = any(
                (e.get("type") == "file" and e.get("name", "").lower().endswith(CODE_EXTS))
                or (e.get("type") == "dir" and e.get("name", "").lower() in CODE_DIRS)
                or (e.get("type") == "file" and e.get("name", "").lower() in {"pyproject.toml", "setup.py", "requirements.txt", "environment.yml", "dockerfile"})
                for e in entries
            )
            return {
                "checked": True,
                "repo": f"{owner}/{repo}",
                "exists": True,
                "stars": int(meta.get("stargazers_count") or 0),
                "has_code_files": has_code,
                "potemkin": not has_code,
                "top_entries": names[:10],
                "note": "verified code repo" if has_code else f"POTEMKIN/empty repo (only: {', '.join(names[:5])})",
            }
    except Exception as e:
        return {"checked": False, "repo": f"{owner}/{repo}", "note": str(e)[:80]}


def lookup_author_openalex(author_name: str) -> dict[str, Any] | None:
    """Fast OpenAlex lookup for senior/last author h-index, works count, and affiliation."""
    name = (author_name or "").strip()
    parts = [p for p in name.split() if p]
    # Skip ambiguous initial-only names like "C. H. Wang" to avoid false celebrity collisions
    if not name or len(name) < 4 or len(parts) < 2 or len(parts[0].rstrip(".")) < 2:
        return None
    params: dict[str, Any] = {
        "search": name,
        "per-page": 4,
        "select": "display_name,works_count,cited_by_count,summary_stats,last_known_institutions",
    }
    mailto = os.environ.get("OPENALEX_MAILTO", "").strip()
    if mailto:
        params["mailto"] = mailto
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if api_key:
        params["api_key"] = api_key
    try:
        with httpx.Client(timeout=5.0) as client:
            r = client.get("https://api.openalex.org/authors", params=params)
            if r.status_code != 200:
                return None
            results = r.json().get("results") or []
            if not results:
                return None
            surname = parts[-1].lower().strip(".,")
            given = parts[0].lower().strip(".,")
            matched = [
                x for x in results
                if surname in (x.get("display_name") or "").lower()
                and given[:3] in (x.get("display_name") or "").lower()
            ]
            if not matched:
                return None
            best = max(matched, key=lambda x: int(x.get("cited_by_count") or 0))
            insts = [i.get("display_name") for i in (best.get("last_known_institutions") or []) if i.get("display_name")]
            stats = best.get("summary_stats") or {}
            return {
                "name": best.get("display_name") or name,
                "works_count": int(best.get("works_count") or 0),
                "cited_by_count": int(best.get("cited_by_count") or 0),
                "h_index": int(stats.get("h_index") or 0),
                "institution": insts[0] if insts else "",
                "institutions": insts,
            }
    except Exception:
        return None


def _lookup_author_by_id_openalex(author_id: str) -> dict[str, Any] | None:
    """Disambiguated OpenAlex author lookup by exact OpenAlex Author ID (zero name collisions)."""
    aid = (author_id or "").strip().split("/")[-1]
    if not aid or not aid.startswith("A"):
        return None
    params: dict[str, Any] = {
        "select": "display_name,works_count,cited_by_count,summary_stats,last_known_institutions",
    }
    mailto = os.environ.get("OPENALEX_MAILTO", "").strip()
    if mailto:
        params["mailto"] = mailto
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if api_key:
        params["api_key"] = api_key
    try:
        with httpx.Client(timeout=4.0) as client:
            r = client.get(f"https://api.openalex.org/authors/{aid}", params=params)
            if r.status_code != 200:
                return None
            best = r.json()
            insts = [i.get("display_name") for i in (best.get("last_known_institutions") or []) if i.get("display_name")]
            stats = best.get("summary_stats") or {}
            return {
                "name": best.get("display_name") or "",
                "works_count": int(best.get("works_count") or 0),
                "cited_by_count": int(best.get("cited_by_count") or 0),
                "h_index": int(stats.get("h_index") or 0),
                "institution": insts[0] if insts else "",
                "institutions": insts,
            }
    except Exception:
        return None


def _lookup_work_openalex(doi: str = "", arxiv_id: str = "") -> dict[str, Any] | None:
    """Single OpenAlex work lookup returning exact cited_by_count, paper institutions, and author IDs."""
    clean_doi = (doi or "").replace("https://doi.org/", "").replace("http://doi.org/", "").strip()
    if not clean_doi and arxiv_id:
        clean_aid = re.sub(r"v\d+$", "", arxiv_id.replace("arXiv:", "").strip())
        if clean_aid:
            clean_doi = f"10.48550/arXiv.{clean_aid}"
    if not clean_doi:
        return None
    params: dict[str, Any] = {"select": "cited_by_count,authorships"}
    mailto = os.environ.get("OPENALEX_MAILTO", "").strip()
    if mailto:
        params["mailto"] = mailto
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if api_key:
        params["api_key"] = api_key
    try:
        with httpx.Client(timeout=4.5) as client:
            r = client.get(f"https://api.openalex.org/works/https://doi.org/{clean_doi}", params=params)
            if r.status_code == 200:
                return r.json()
    except Exception:
        pass
    return None


def assess_paper_confidence(
    venue: str = "",
    authors: str = "",
    abstract: str = "",
    doi: str = "",
    arxiv_id: str = "",
    biorxiv_id: str = "",
    code_url: str = "",
    cited_by_count: int = 0,
    is_non_paper: bool = False,
    tracked_researchers: set[str] | None = None,
) -> dict[str, Any]:
    """Deterministic credibility assessment aligned with config/quality-heuristics.md.

    Used automatically on External Search imports and as a fallback when no explicit
    agent screening was provided.
    """
    vt = classify_venue_tier(
        venue=venue,
        doi=doi,
        arxiv_id=arxiv_id,
        biorxiv_id=biorxiv_id,
        is_non_paper=is_non_paper,
    )
    stype = vt["source_type"]
    vtier = vt["venue_tier"]

    if stype == "news":
        return {"confidence": "", "confidence_reason": "Non-research item / news.", "score": 0.0, **vt}

    # Tier-1 Flagship Peer-Reviewed -> auto-high
    if stype == "peer_reviewed" and vtier == 1:
        reasons = [f"Tier-1 peer-reviewed ({venue.strip() or 'flagship'})"]
        if cited_by_count >= 50:
            reasons.append(f"{cited_by_count} citations")
        return {
            "confidence": "high",
            "confidence_reason": " · ".join(reasons)[:160],
            "score": 3.5,
            **vt,
        }

    score = 0.0
    flags: list[str] = []
    provenance_gate = False

    if stype == "peer_reviewed" and vtier == 2:
        score += 1.5
        provenance_gate = True
        flags.append(f"Tier-2 peer-reviewed ({venue.strip()}: +1.5)")
    elif stype == "caution_venue":
        score -= 1.0
        flags.append(f"Tier-3 caution venue ({venue.strip() or 'red-flag'}: -1.0)")
    else:
        if vt.get("non_standard_server"):
            score -= 0.5
            flags.append(f"Non-standard preprint ({venue.strip()}: -0.5)")

    # Fetch disambiguated work-level metadata from OpenAlex (citations + exact author IDs + paper institutions)
    work = _lookup_work_openalex(doi=doi, arxiv_id=arxiv_id) if (doi or arxiv_id) else None
    work_auth_meta = extract_author_lab_metadata(work.get("authorships")) if work else {}
    cites = max(int(cited_by_count or 0), int((work or {}).get("cited_by_count") or 0))
    paper_insts: list[str] = []
    work_author_ids: list[str] = []
    if work:
        for au in work.get("authorships") or []:
            aid = (au.get("author") or {}).get("id") or ""
            if aid:
                work_author_ids.append(aid)
            for inst in au.get("institutions") or []:
                iname = (inst.get("display_name") or "").strip()
                if iname and iname not in paper_insts:
                    paper_insts.append(iname)

    # Tracked researcher match
    auth_list = [a.strip() for a in (authors or "").split(",") if a.strip() and "et al" not in a.lower()]
    tracked_lower = {t.lower() for t in (tracked_researchers or set())}
    if any(a.lower() in tracked_lower for a in auth_list):
        score += 1.0
        provenance_gate = True
        flags.append("tracked researcher (+1)")

    # Disambiguated senior-author provenance (prefer exact OpenAlex author IDs from work; fallback to strict name lookup)
    best_prov: dict[str, Any] | None = None
    if work_author_ids:
        for aid in reversed(work_author_ids[-2:]):
            p = _lookup_author_by_id_openalex(aid)
            if p and (best_prov is None or p["h_index"] > best_prov["h_index"]):
                best_prov = p
                if p["h_index"] >= 60:
                    break
    else:
        cand_authors = auth_list[-2:] if len(auth_list) >= 2 else auth_list
        for a in reversed(cand_authors):
            p = lookup_author_openalex(a)
            if p and (best_prov is None or p["h_index"] > best_prov["h_index"]):
                best_prov = p
                if p["h_index"] >= 60:
                    break

    all_insts = list(paper_insts)
    if best_prov:
        h = best_prov["h_index"]
        works = best_prov["works_count"]
        for iname in best_prov.get("institutions") or []:
            if iname and iname not in all_insts:
                all_insts.append(iname)
        if h >= 60:
            score += 2.0
            provenance_gate = True
            flags.append(f"{best_prov['name']} h={h} (+2)")
        elif h >= 25:
            score += 1.0
            provenance_gate = True
            flags.append(f"{best_prov['name']} h={h} (+1)")
        elif works < 5 and h < 10 and len(auth_list) <= 2:
            score -= 1.0
            flags.append(f"thin author record h={h} (-1)")

    # Top research institution check (paper institutions OR senior author's institutions)
    top_inst = next((iname for iname in all_insts if TOP_INSTITUTIONS_RE.search(iname)), "")
    if top_inst:
        score += 1.0
        provenance_gate = True
        flags.append(f"{top_inst.split(',')[0][:26]} (+1)")
    elif len(paper_insts) >= 3:
        score += 1.0
        provenance_gate = True
        flags.append(f"{len(paper_insts)} institutions (+1)")

    # Citation impact
    if cites >= 50:
        score += 1.5
        if cites >= 100:
            provenance_gate = True
        flags.append(f"{cites} citations (+1.5)")
    elif cites >= 15:
        score += 0.5
        flags.append(f"{cites} citations (+0.5)")

    # Accepted at named top venue mentioned in abstract
    if ACCEPTED_TOP_VENUE_RE.search(abstract or ""):
        score += 1.0
        provenance_gate = True
        flags.append("accepted top venue (+1)")

    # GitHub code check if URL present
    blob = f"{code_url or ''} {abstract or ''}"
    m_gh = re.search(r"https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", blob)
    if m_gh:
        cc = verify_github_repo(m_gh.group(0))
        if cc.get("checked"):
            if cc.get("potemkin"):
                score -= 1.5
                flags.append("Potemkin/empty repo (-1.5)")
            elif cc.get("has_code_files"):
                score += 1.0
                flags.append("verified code (+1)")

    # Map score -> tier with rubric hard gates
    if stype == "caution_venue":
        conf = "medium" if (score >= 1.5 and provenance_gate) else "low"
    elif stype == "preprint":
        if score >= 3.0 and provenance_gate:
            conf = "high"
        elif score >= 0.5:
            conf = "medium"
        else:
            conf = "low"
    else:  # Tier-2 peer-reviewed
        if score >= 2.5:
            conf = "high"
        elif score >= 0.5:
            conf = "medium"
        else:
            conf = "low"

    prefix = f"Auto-screened {vt['venue_label'].lower()} ({score:+.1f} -> {conf})"
    detail = "; ".join(flags)
    reason = f"{prefix}: {detail}" if detail else prefix
    # Derive best senior_author & affiliation (preferring work-level OpenAlex authorships, then best_prov)
    derived_senior = work_auth_meta.get("senior_author") or ""
    derived_role = work_auth_meta.get("senior_author_role") or ""
    derived_affil = work_auth_meta.get("affiliation") or ""
    if not derived_senior:
        derived_senior, derived_role = infer_senior_from_authors_str(authors)
    if not derived_affil and best_prov and best_prov.get("institution"):
        derived_affil = _clean_institution_name(best_prov["institution"])
    return {
        "confidence": conf,
        "confidence_reason": reason[:160],
        "score": round(score, 2),
        "authors_full": work_auth_meta.get("authors") or "",
        "senior_author": derived_senior,
        "senior_author_role": derived_role,
        "affiliation": derived_affil,
        **vt,
    }


def enrich_shortlist_provenance(candidates: list[dict[str, Any]], max_preprint_checks: int = 20) -> list[dict[str, Any]]:
    """Attach deterministic venue_tier, source_type, OpenAlex senior-author h-index, and GitHub repo verification."""
    checked_preprints = 0
    for c in candidates:
        vt = classify_venue_tier(
            venue=c.get("venue") or "",
            doi=c.get("doi") or "",
            arxiv_id=c.get("arxiv_id") or "",
            biorxiv_id=c.get("biorxiv_id") or "",
        )
        c["source_type"] = vt["source_type"]
        c["venue_tier"] = vt["venue_tier"]
        c["venue_label"] = vt["venue_label"]

        # For preprints and caution venues in the top shortlist, enrich author & GitHub verification
        if vt["source_type"] in ("preprint", "caution_venue") and checked_preprints < max_preprint_checks:
            checked_preprints += 1
            auth_list = c.get("author_list") or [a.strip() for a in (c.get("authors") or "").split(",") if a.strip() and "et al" not in a.lower()]
            senior = auth_list[-1] if auth_list else ""
            if senior:
                prov = lookup_author_openalex(senior)
                if prov:
                    c["senior_author_provenance"] = prov
                    if not c.get("senior_author"):
                        c["senior_author"] = senior
                        c["senior_author_role"] = "last"
                    if not c.get("affiliation") and prov.get("institution"):
                        c["affiliation"] = _clean_institution_name(prov["institution"])

            # Check claimed GitHub repo if present in abstract / code_url
            blob = f"{c.get('code_url') or ''} {c.get('abstract') or ''} {c.get('comment') or ''}"
            m_gh = re.search(r"https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", blob)
            if m_gh:
                c["code_check"] = verify_github_repo(m_gh.group(0))
    return candidates
