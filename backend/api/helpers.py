"""Helper utilities: BibTeX formatting, safe SQLite backup, PDF figure extraction, and optional LLM Q&A."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import unicodedata
from pathlib import Path
from typing import Any

import httpx

from backend.config import BACKUP_DIR, CONFIG_DIR, DB_PATH, ICLOUD_BACKUP_DIR, IMAGES_DIR, PDF_DIR


def _ascii_slug(s: str) -> str:
    import unicodedata

    norm = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-zA-Z0-9]", "", norm).lower()


_INNER_GROUP_RE = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
# A spaced em/en dash or middle dot starts a trailing note ("— 26 authors", "· ADNI + AIBL").
_TRAILING_NOTE_RE = re.compile(r"\s+[—–·]\s.*$", re.S)
_ET_AL_SUFFIX_RE = re.compile(r"\s+(?:et\s*al\.?|and\s+(?:others|colleagues))$", re.I)
# A part made only of initials ("B.", "A.L.", "J-P.", "MM"): the given names of a
# "Family, Initials" author such as "Dai, B.; Yan, Y.".
_INITIALS_RE = re.compile(r"^(?:[A-Z]\.?[\s-]?){1,4}$")


def _strip_author_notes(raw: str) -> str:
    """Remove parenthetical/bracketed notes and trailing commentary from an author string.

    Stored author strings often carry affiliations or counts, e.g.
    ``"Jingyun Chen et al. (Lequan Yu, HKU; Yongbing Zhang, HIT Shenzhen)"`` or
    ``"…, Tristan Miller — 14 authors"``. Commas and semicolons inside those notes
    must not be read as author separators.
    """
    s = raw
    # Drop balanced groups innermost-first, so nested notes go too.
    prev = None
    while prev != s:
        prev = s
        s = _INNER_GROUP_RE.sub(" ", s)
    # An unclosed "(" or "[" runs to the end of the string; drop it and the rest.
    s = re.split(r"[(\[]", s, maxsplit=1)[0]
    s = s.replace(")", " ").replace("]", " ")
    s = _TRAILING_NOTE_RE.sub("", s)
    # Footnote markers for co-first / corresponding authors.
    s = re.sub(r"[*†‡]", "", s)
    return s


def _parse_author_list(authors_str: str) -> list[tuple[str, str]]:
    """Parse stored author string into list of (given, family) tuples.

    Strips parenthetical notes (affiliations, author counts), ellipses and 'et al.',
    and rejoins "Family, Initials" pairs ("Hu, Y.; Wang, J.").
    """
    raw = _strip_author_notes((authors_str or "").strip())
    if not raw.strip():
        return []
    # Normalize unicode ellipsis and split on commas/semicolons
    cleaned = raw.replace("…", ",").replace("...", ",")
    parts = [" ".join(p.split()) for p in re.split(r"[,;]+", cleaned)]
    parts = [p for p in parts if p]
    out: list[tuple[str, str]] = []
    prev_family_only = False
    for p in parts:
        low = p.lower().rstrip(".")
        if low in {"et al", "etal", "and others", "others", "and colleagues", "unknown"}:
            prev_family_only = False
            continue
        p = _ET_AL_SUFFIX_RE.sub("", p).strip()
        if not p:
            continue
        if prev_family_only and _INITIALS_RE.match(p):
            out[-1] = (p, out[-1][1])
            prev_family_only = False
            continue
        tokens = p.split()
        if len(tokens) == 1:
            out.append(("", tokens[0]))
            prev_family_only = True
        else:
            out.append((" ".join(tokens[:-1]), tokens[-1]))
            prev_family_only = False
    return out


def _is_conference_venue(venue: str) -> bool:
    v = (venue or "").lower()
    return any(
        k in v
        for k in (
            "neurips",
            "icml",
            "iclr",
            "cvpr",
            "iccv",
            "eccv",
            "miccai",
            "aaai",
            "acl",
            "emnlp",
            "naacl",
            "kdd",
            "sigkdd",
            "cscw",
            "chi ",
            "facct",
            "aies",
            "proceedings of",
            "conference on",
            "workshop on",
            "colm",
        )
    )


def _make_cite_key(paper: sqlite3.Row | dict[str, Any], used: set[str] | None = None) -> str:
    authors = _parse_author_list(paper["authors"] or "")
    first_family = _ascii_slug(authors[0][1]) if authors else "paper"
    if not first_family:
        first_family = "paper"
    year = re.sub(r"[^0-9]", "", (paper["pub_date"] or paper["date_added"] or "2026")[:4]) or "2026"
    title_words = re.findall(r"[a-zA-Z0-9]+", (paper["title"] or "").lower())
    stop = {"a", "an", "the", "of", "for", "in", "on", "to", "with", "and", "by", "from", "via", "using"}
    kw = next((w for w in title_words if w not in stop and len(w) > 2), "paper")
    base = f"{first_family}{year}{kw}"
    if used is None:
        return base
    if base not in used:
        used.add(base)
        return base
    for suffix_idx in range(1, 200):
        # a -> b -> c ... then numeric fallback
        suf = chr(ord("a") + suffix_idx) if suffix_idx < 26 else str(suffix_idx)
        cand = f"{base}{suf}"
        if cand not in used:
            used.add(cand)
            return cand
    return f"{base}_{len(used)}"


def _bib_escape(text: str) -> str:
    return (text or "").replace("\\", "").replace("{", "\\{").replace("}", "\\}").replace("&", "\\&").replace("%", "\\%")


def _is_preprint_venue(paper: sqlite3.Row | dict[str, Any]) -> bool:
    venue = (paper["venue"] or "").strip().lower()
    if bool(paper["arxiv_id"]) and (not venue or venue.startswith("arxiv") or venue == "preprint"):
        return True
    return any(k in venue for k in ("arxiv", "biorxiv", "medrxiv", "chemrxiv", "preprints.org", "research square"))


def format_bibtex(paper: sqlite3.Row | dict[str, Any], cite_key: str | None = None) -> str:
    ck = cite_key or _make_cite_key(paper)
    authors = _parse_author_list(paper["authors"] or "")
    year = re.sub(r"[^0-9]", "", (paper["pub_date"] or paper["date_added"] or "2026")[:4]) or "2026"

    venue = (paper["venue"] or "").strip()
    is_preprint = _is_preprint_venue(paper)
    is_conf = (not is_preprint) and _is_conference_venue(venue)
    entry_type = "misc" if is_preprint else ("inproceedings" if is_conf else "article")

    lines = [f"@{entry_type}{{{ck},"]
    lines.append(f'  title = {{{_bib_escape(paper["title"] or "")}}},')
    if authors:
        formatted_au = " and ".join(f"{fam}, {giv}" if giv else fam for giv, fam in authors)
        lines.append(f"  author = {{{_bib_escape(formatted_au)}}},")
    lines.append(f"  year = {{{year}}},")
    if venue and not is_preprint:
        field = "booktitle" if is_conf else "journal"
        lines.append(f"  {field} = {{{_bib_escape(venue)}}},")
    elif venue and is_preprint and not paper["arxiv_id"]:
        lines.append(f"  howpublished = {{{_bib_escape(venue)}}},")
    if paper["arxiv_id"]:
        lines.append(f'  eprint = {{{paper["arxiv_id"]}}},')
        lines.append("  archivePrefix = {arXiv},")
    if paper["doi"]:
        lines.append(f'  doi = {{{paper["doi"]}}},')
    if paper["url"]:
        lines.append(f'  url = {{{paper["url"]}}},')
    lines.append("}")
    return "\n".join(lines)


def export_bibtex(papers: list[sqlite3.Row | dict[str, Any]]) -> str:
    used: set[str] = set()
    entries = [format_bibtex(p, cite_key=_make_cite_key(p, used)) for p in papers]
    return "\n\n".join(entries) + ("\n" if entries else "")


def export_ris(papers: list[sqlite3.Row | dict[str, Any]]) -> str:
    """Format papers as strict RIS (EndNote, Zotero, Paperpile, Mendeley)."""
    used: set[str] = set()
    blocks: list[str] = []
    for p in papers:
        ck = _make_cite_key(p, used)
        venue = (p["venue"] or "").strip()
        is_preprint = _is_preprint_venue(p)
        is_conf = (not is_preprint) and _is_conference_venue(venue)
        ty = "GEN" if is_preprint else ("CONF" if is_conf else "JOUR")

        pub_date = (p["pub_date"] or p["date_added"] or "").strip()
        year = re.sub(r"[^0-9]", "", pub_date[:4])
        lines = [f"TY  - {ty}", f"ID  - {ck}", f'TI  - {(p["title"] or "").strip()}']
        for giv, fam in _parse_author_list(p["authors"] or ""):
            lines.append(f"AU  - {fam}, {giv}" if giv else f"AU  - {fam}")
        if year:
            lines.append(f"PY  - {year}")
        if len(pub_date) >= 10 and pub_date[4] == "-" and pub_date[7] == "-":
            lines.append(f"DA  - {pub_date[:10].replace('-', '/')}")
        if venue:
            lines.append(f"JO  - {venue}")
        if p["doi"]:
            lines.append(f'DO  - {p["doi"]}')
        if p["url"]:
            lines.append(f'UR  - {p["url"]}')
        notes_parts = [f"Citekey: {ck}"]
        if p["arxiv_id"]:
            notes_parts.append(f"arXiv:{p['arxiv_id']}")
        if "pmid" in p.keys() and p["pmid"]:
            notes_parts.append(f"PMID:{p['pmid']}")
        lines.append(f"N1  - {' | '.join(notes_parts)}")
        summary = ((p["summary"] if "summary" in p.keys() else "") or "").strip()
        if summary:
            lines.append(f"AB  - {' '.join(summary.split())[:1500]}")
        lines.append("ER  - ")
        blocks.append("\r\n".join(lines))
    return "\r\n\r\n".join(blocks) + ("\r\n" if blocks else "")


def export_csl_json(papers: list[sqlite3.Row | dict[str, Any]]) -> str:
    """Format papers as CSL-JSON (Pandoc, Quarto, Zotero, Obsidian)."""
    used: set[str] = set()
    items: list[dict[str, Any]] = []
    for p in papers:
        ck = _make_cite_key(p, used)
        venue = (p["venue"] or "").strip()
        is_preprint = _is_preprint_venue(p)
        is_conf = (not is_preprint) and _is_conference_venue(venue)
        ctype = "article" if is_preprint else ("paper-conference" if is_conf else "article-journal")

        entry: dict[str, Any] = {
            "id": ck,
            "type": ctype,
            "title": (p["title"] or "").strip(),
        }
        au_list = _parse_author_list(p["authors"] or "")
        if au_list:
            entry["author"] = [
                ({"family": fam, "given": giv} if giv else {"literal": fam}) for giv, fam in au_list
            ]
        pub_date = (p["pub_date"] or p["date_added"] or "").strip()
        date_parts = [int(x) for x in re.findall(r"\d+", pub_date[:10])[:3]]
        if date_parts:
            entry["issued"] = {"date-parts": [date_parts]}
        if venue:
            entry["container-title"] = venue
        if p["doi"]:
            entry["DOI"] = p["doi"]
        if p["url"]:
            entry["URL"] = p["url"]
        if "pmid" in p.keys() and p["pmid"]:
            entry["PMID"] = p["pmid"]
        if p["arxiv_id"]:
            entry["note"] = f"arXiv:{p['arxiv_id']}"
        summary = ((p["summary"] if "summary" in p.keys() else "") or "").strip()
        if summary:
            entry["abstract"] = " ".join(summary.split())[:1500]
        items.append(entry)
    return json.dumps(items, indent=2, ensure_ascii=False) + "\n"


def extract_pdf_figures(pdf_path: Path, slug: str, max_figs: int = 2) -> list[str]:
    """Extract up to max_figs composite figures (caption-anchored first, XObject raster fallback)."""
    out_dir = IMAGES_DIR / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    try:
        from backend.pdf.figures import detect_figures_isolated

        cat_dir = out_dir / "_detected"
        detected = detect_figures_isolated(str(pdf_path), str(cat_dir))
        if detected:
            for idx, item in enumerate(detected[:max_figs], start=1):
                src = cat_dir / item["image_filename"]
                if src.is_file():
                    dst = out_dir / f"fig{idx}.png"
                    shutil.copy2(src, dst)
                    saved.append(f"pdfs/images/{slug}/fig{idx}.png")
            shutil.rmtree(cat_dir, ignore_errors=True)
            if saved:
                return saved
        shutil.rmtree(cat_dir, ignore_errors=True)
    except Exception:
        pass

    try:
        import fitz  # PyMuPDF
    except ImportError:
        return []

    try:
        doc = fitz.open(str(pdf_path))
        candidates: list[tuple[int, int, bytes, str]] = []
        seen_xref: set[int] = set()
        for page_num in range(min(len(doc), 15)):
            page = doc[page_num]
            for info in page.get_images(full=True):
                xref = info[0]
                if xref in seen_xref:
                    continue
                seen_xref.add(xref)
                base = doc.extract_image(xref)
                w, h = base.get("width", 0), base.get("height", 0)
                img_bytes = base.get("image", b"")
                ext = base.get("ext", "png")
                if w >= 300 and h >= 220 and len(img_bytes) >= 25_000:
                    candidates.append((w * h, page_num, img_bytes, ext))
        doc.close()
        candidates.sort(key=lambda x: (-x[0], x[1]))
        for idx, (_, _, img_bytes, ext) in enumerate(candidates[:max_figs], start=1):
            fname = f"fig{idx}.{ext}"
            (out_dir / fname).write_bytes(img_bytes)
            saved.append(f"pdfs/images/{slug}/{fname}")
    except Exception:
        return []
    return saved


def _pdf_space_rect(rect: Any, page: Any) -> list[float]:
    """Annotation rect in PDF user space (origin bottom-left, like PDF.js destinations)."""
    try:
        r = rect * ~page.transformation_matrix
        r.normalize()
        return [round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)]
    except Exception:
        return []


def file_sha256(path: Path) -> str:
    """Hex SHA-256 of a file's bytes, or '' if it does not exist."""
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pdf_download_filename(paper: sqlite3.Row | dict[str, Any], label: str = "", is_primary: bool = True) -> str:
    """Clean `FirstAuthor_Year_slug[_Label].pdf` name for "Save As" downloads."""

    def ascii_token(text: str, limit: int) -> str:
        text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
        return re.sub(r"[^A-Za-z0-9-]+", "-", text).strip("-")[:limit].strip("-")

    # Drop parenthetical affiliations/notes first, e.g. "A. Chen et al. (B. Yu, HKU; ...)" -> Chen.
    authors = _parse_author_list(re.sub(r"\([^)]*\)?", " ", paper["authors"] or ""))
    first = ascii_token(authors[0][1], 40) if authors else ""
    year = re.sub(r"[^0-9]", "", (paper["pub_date"] or "")[:4])
    parts = [first or "Paper", year, ascii_token(paper["slug"] or "", 60)]
    if not is_primary and label:
        parts.append(ascii_token(label, 30))
    return "_".join(p for p in parts if p) + ".pdf"


def extract_pdf_annotations(pdf_path: Path) -> list[dict[str, Any]]:
    """Extract highlights, underlines, and sticky/freetext notes embedded in a PDF (e.g., from Apple Preview)."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return []

    if not pdf_path.exists():
        return []

    out: list[dict[str, Any]] = []
    try:
        doc = fitz.open(str(pdf_path))
        for pno in range(len(doc)):
            page = doc[pno]
            annots = page.annots()
            if not annots:
                continue
            for annot in annots:
                atype = (annot.type[1] or "") if annot.type else ""
                if atype not in {"Highlight", "Underline", "Squiggly", "StrikeOut", "Text", "FreeText"}:
                    continue
                note = ((annot.info or {}).get("content") or "").strip()
                quote = ""
                if atype in {"Highlight", "Underline", "Squiggly", "StrikeOut"}:
                    try:
                        verts = annot.vertices
                        if verts and len(verts) >= 4:
                            chunks: list[str] = []
                            for i in range(0, len(verts) - 3, 4):
                                quad = fitz.Quad(verts[i : i + 4])
                                txt = page.get_textbox(quad.rect).strip()
                                if txt:
                                    chunks.append(" ".join(txt.split()))
                            quote = " ".join(chunks).strip()
                        if not quote:
                            quote = " ".join(page.get_textbox(annot.rect).split()).strip()
                    except Exception:
                        quote = ""
                if quote or note:
                    out.append(
                        {
                            "page": pno + 1,
                            "kind": atype.lower(),
                            "quote": quote[:1200],
                            "note": note[:1200],
                            "rect": _pdf_space_rect(annot.rect, page),
                        }
                    )
        doc.close()
    except Exception:
        return []
    return out


def run_safe_backup(sync_pdfs_to_icloud: bool = True, keep_snapshots: int = 14) -> dict[str, Any]:
    """Use SQLite's online .backup() API to write consistent local + iCloud backups."""
    ts = time.strftime("%Y%m%d-%H%M%S")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    local_snap = BACKUP_DIR / f"research-{ts}.db"

    src = sqlite3.connect(str(DB_PATH), timeout=30.0)
    dst = sqlite3.connect(str(local_snap))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    # Mirror personal gitignored YAML configs alongside local DB backup
    local_cfg_dir = BACKUP_DIR / "config"
    local_cfg_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("topics.yaml", "plans.yaml", "sources.yaml"):
        src_cfg = CONFIG_DIR / fname
        if src_cfg.exists():
            shutil.copy2(src_cfg, local_cfg_dir / fname)

    # Prune old local snapshots
    snaps = sorted(BACKUP_DIR.glob("research-*.db"), reverse=True)
    for old in snaps[keep_snapshots:]:
        old.unlink(missing_ok=True)

    result: dict[str, Any] = {
        "local_backup": str(local_snap),
        "size_mb": round(local_snap.stat().st_size / (1024 * 1024), 2),
        "icloud_synced": False,
    }

    if ICLOUD_BACKUP_DIR.parent.parent.exists():
        ICLOUD_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        icloud_db_dir = ICLOUD_BACKUP_DIR / "db"
        icloud_db_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local_snap, icloud_db_dir / local_snap.name)
        shutil.copy2(local_snap, icloud_db_dir / "research-latest.db")
        icloud_snaps = sorted(icloud_db_dir.glob("research-20*.db"), reverse=True)
        for old in icloud_snaps[keep_snapshots:]:
            old.unlink(missing_ok=True)
        result["icloud_db"] = str(icloud_db_dir / "research-latest.db")
        result["icloud_synced"] = True

        icloud_cfg_dir = ICLOUD_BACKUP_DIR / "config"
        icloud_cfg_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("topics.yaml", "plans.yaml", "sources.yaml"):
            src_cfg = CONFIG_DIR / fname
            if src_cfg.exists():
                shutil.copy2(src_cfg, icloud_cfg_dir / fname)

        if sync_pdfs_to_icloud and PDF_DIR.exists():
            icloud_pdfs = ICLOUD_BACKUP_DIR / "pdfs"
            icloud_pdfs.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["rsync", "-a", "--ignore-existing", f"{PDF_DIR}/", f"{icloud_pdfs}/"],
                check=False,
                capture_output=True,
                timeout=120,
            )
            result["icloud_pdfs"] = str(icloud_pdfs)

    return result


def _resolve_ask_order(provider: str = "auto") -> tuple[list[str], dict[str, dict[str, str]]]:
    from dotenv import load_dotenv
    from backend.config import ROOT_DIR

    load_dotenv(ROOT_DIR / ".env", override=True)
    cfg = {
        "anthropic": {
            "key": os.environ.get("ANTHROPIC_API_KEY", "").strip(),
            "model": os.environ.get("RF_ANTHROPIC_MODEL", "claude-sonnet-5-5").strip() or "claude-sonnet-5-5",
        },
        "openai": {
            "key": os.environ.get("OPENAI_API_KEY", "").strip(),
            "model": os.environ.get("RF_OPENAI_MODEL", "gpt-6-luna").strip() or "gpt-6-luna",
        },
        "gemini": {
            "key": os.environ.get("GEMINI_API_KEY", "").strip(),
            "model": os.environ.get("RF_GEMINI_MODEL", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen",
        },
        "ollama": {
            "key": os.environ.get("OLLAMA_URL", "").strip(),
            "model": os.environ.get("RF_OLLAMA_MODEL", "llama3.1").strip() or "llama3.1",
        },
    }
    available = [name for name in ("anthropic", "openai", "gemini", "ollama") if cfg[name]["key"]]
    req_prov = (provider or "auto").strip().lower()
    env_pref = os.environ.get("RF_ASK_PROVIDER", "").strip().lower()
    if req_prov != "auto":
        order = [req_prov] if req_prov in available else []
    else:
        order = list(available)
        if env_pref in order:
            order.remove(env_pref)
            order.insert(0, env_pref)
    return order, cfg


def get_ask_provider_status(provider: str = "auto") -> dict[str, Any]:
    """Report which optional LLM provider would run and all provider options (without exposing secrets)."""
    order, cfg = _resolve_ask_order(provider)
    auto_order, _ = _resolve_ask_order("auto")
    all_names: list[str] = list(auto_order)
    for name in ("openai", "anthropic", "gemini", "ollama"):
        if name not in all_names:
            all_names.append(name)
    providers = [
        {
            "id": name,
            "model": cfg[name]["model"],
            "configured": bool(cfg[name]["key"]),
        }
        for name in all_names
    ]
    if not order:
        return {"has_provider": False, "provider": None, "model": None, "providers": providers}
    top = order[0]
    return {"has_provider": True, "provider": top, "model": cfg[top]["model"], "providers": providers}


async def synthesize_answer_optional(
    question: str,
    context_md: str,
    provider: str = "auto",
    *,
    system_prompt: str | None = None,
    max_tokens: int = 1400,
    cacheable_context: bool = False,
) -> dict[str, Any]:
    """Optional LLM synthesis if the user configured an API key or Ollama; otherwise returns handoff mode."""
    order, cfg = _resolve_ask_order(provider)
    req_prov = (provider or "auto").strip().lower()
    if not order:
        if req_prov != "auto" and any(cfg[n]["key"] for n in cfg):
            return {"mode": "handoff", "answer": None, "provider": req_prov, "error": f"Provider '{req_prov}' is not configured in .env."}
        return {"mode": "handoff", "answer": None, "provider": None}

    sys_prompt = system_prompt or (
        "You are a technical medical-AI research librarian. Answer the user's question strictly using the provided "
        "retrieved papers and concepts from their personal library. Cite papers by their exact `[slug]` and bold key "
        "numbers. State gaps or contradictions honestly. Keep it concise and dense (NeurIPS/MICCAI level)."
    )
    if cacheable_context:
        user_prompt = f"Context:\n{context_md}\n\nQuestion: {question}"
    else:
        user_prompt = f"Question: {question}\n\nRetrieved Library Context:\n{context_md}"

    def _err_msg(resp: httpx.Response) -> str:
        try:
            body = resp.json()
            if isinstance(body, dict):
                err = body.get("error")
                if isinstance(err, dict) and err.get("message"):
                    return f"HTTP {resp.status_code}: {str(err['message'])[:200]}"
                if isinstance(err, str):
                    return f"HTTP {resp.status_code}: {err[:200]}"
        except Exception:
            pass
        return f"HTTP {resp.status_code}"

    errors: list[str] = []
    async with httpx.AsyncClient(timeout=60.0) as client:
        for chosen in order:
            try:
                if chosen == "anthropic" and cfg["anthropic"]["key"]:
                    anthropic_key = cfg["anthropic"]["key"]
                    model = cfg["anthropic"]["model"]
                    if cacheable_context:
                        anth_messages = [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": context_md, "cache_control": {"type": "ephemeral"}},
                                    {"type": "text", "text": f"Question: {question}"},
                                ],
                            }
                        ]
                    else:
                        anth_messages = [{"role": "user", "content": user_prompt}]
                    r = await client.post(
                        "https://api.anthropic.com/v1/messages",
                        headers={
                            "x-api-key": anthropic_key,
                            "anthropic-version": "2023-06-01",
                            "content-type": "application/json",
                        },
                        json={
                            "model": model,
                            "max_tokens": max_tokens,
                            "system": sys_prompt,
                            "messages": anth_messages,
                        },
                    )
                    if r.status_code >= 400:
                        errors.append(f"anthropic ({model}): {_err_msg(r)}")
                        continue
                    text = r.json()["content"][0]["text"]
                    return {"mode": "synthesized", "answer": text, "provider": f"anthropic ({model})"}

                if chosen == "openai" and cfg["openai"]["key"]:
                    openai_key = cfg["openai"]["key"]
                    model = cfg["openai"]["model"]
                    r = await client.post(
                        "https://api.openai.com/v1/chat/completions",
                        headers={"Authorization": f"Bearer {openai_key}"},
                        json={
                            "model": model,
                            "max_completion_tokens": max_tokens,
                            "messages": [
                                {"role": "system", "content": sys_prompt},
                                {"role": "user", "content": user_prompt},
                            ],
                        },
                    )
                    if r.status_code >= 400:
                        errors.append(f"openai ({model}): {_err_msg(r)}")
                        continue
                    text = r.json()["choices"][0]["message"]["content"]
                    return {"mode": "synthesized", "answer": text, "provider": f"openai ({model})"}

                if chosen == "gemini" and cfg["gemini"]["key"]:
                    gemini_key = cfg["gemini"]["key"]
                    primary = cfg["gemini"]["model"]
                    candidates = [primary] + (["gemini-3.8-flash"] if primary != "gemini-3.8-flash" else [])
                    last_err = ""
                    for model in candidates:
                        r = await client.post(
                            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                            headers={"x-goog-api-key": gemini_key, "Content-Type": "application/json"},
                            json={
                                "systemInstruction": {"parts": [{"text": sys_prompt}]},
                                "contents": [{"parts": [{"text": user_prompt}]}],
                                "generationConfig": {"maxOutputTokens": max_tokens},
                            },
                        )
                        if r.status_code >= 400:
                            last_err = f"gemini ({model}): {_err_msg(r)}"
                            if r.status_code in (429, 404) and model != candidates[-1]:
                                continue
                            break
                        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                        return {"mode": "synthesized", "answer": text, "provider": f"gemini ({model})"}
                    if last_err:
                        errors.append(last_err)
                        continue

                if chosen == "ollama" and cfg["ollama"]["key"]:
                    ollama_url = cfg["ollama"]["key"]
                    model = cfg["ollama"]["model"]
                    payload: dict[str, Any] = {
                        "model": model,
                        "stream": False,
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    }
                    num_ctx_raw = os.environ.get("RF_OLLAMA_NUM_CTX", "").strip()
                    if num_ctx_raw.isdigit() and int(num_ctx_raw) > 0:
                        payload["options"] = {"num_ctx": int(num_ctx_raw)}
                    r = await client.post(f"{ollama_url.rstrip('/')}/api/chat", json=payload)
                    if r.status_code >= 400:
                        errors.append(f"ollama ({model}): {_err_msg(r)}")
                        continue
                    text = r.json()["message"]["content"]
                    return {"mode": "synthesized", "answer": text, "provider": f"ollama ({model})"}
            except Exception as e:
                errors.append(f"{chosen}: {str(e)[:200]}")

    return {
        "mode": "handoff",
        "answer": None,
        "provider": order[0] if order else None,
        "error": " | ".join(errors) if errors else None,
    }
