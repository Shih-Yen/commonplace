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
    """Pick up to max_figs key figures by caption-anchored detection, without the DB catalog.

    For callers without a DB connection (deep-read sweeps). The API uses
    backend.pdf.key_figures.refresh_key_figures, which shares the reader's figure catalog.
    Never falls back to raw embedded images: those are often single tiles of a composite.
    """
    from backend.pdf.figures import detect_figures_isolated
    from backend.pdf.key_figures import rank_key_figures, write_key_images

    tmp_dir = IMAGES_DIR / slug / "_detected"
    shutil.rmtree(tmp_dir, ignore_errors=True)
    try:
        detected = detect_figures_isolated(str(pdf_path), str(tmp_dir))
        for item in detected:
            item["image_path"] = f"pdfs/images/{slug}/_detected/{item['image_filename']}"
        picks = rank_key_figures(detected, max_figs)
        return write_key_images(slug, picks) if picks else []
    except Exception:
        return []
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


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


# The Model menu's stronger choice for each provider: each one's flagship (Anthropic's is Opus,
# its default heavy model). Slower and dearer per question than the default (fast) models, so
# Auto never picks them; RF_<PROVIDER>_STRONG_MODEL changes one.
STRONG_ASK_MODELS = {
    "openai": "gpt-6.3-astra",
    "anthropic": "claude-opus-5-5",
    "gemini": "gemini-4-carbon",
}
STRONG_SUFFIX = ":strong"
ASK_TIMEOUT_S = 60.0
STRONG_ASK_TIMEOUT_S = 300.0
# Reasoning and thinking tokens count against the output cap; the answer itself stays short.
STRONG_MAX_TOKENS = 16000
# Anthropic models that take `output_config.effort` and the server-side refusal fallback.
_ANTHROPIC_EFFORT_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}


def _split_choice(provider: str) -> tuple[str, bool]:
    """'openai:strong' → ('openai', True); 'auto' → ('auto', False)."""
    p = (provider or "auto").strip().lower()
    if p.endswith(STRONG_SUFFIX):
        return p[: -len(STRONG_SUFFIX)], True
    return p, False


def _resolve_ask_order(provider: str = "auto") -> tuple[list[str], dict[str, dict[str, str]]]:
    from dotenv import load_dotenv
    from backend.config import ROOT_DIR

    load_dotenv(ROOT_DIR / ".env", override=True)

    def strong(name: str) -> str:
        env = f"RF_{name.upper()}_STRONG_MODEL"
        return os.environ.get(env, "").strip() or STRONG_ASK_MODELS[name]

    cfg = {
        "anthropic": {
            "key": os.environ.get("ANTHROPIC_API_KEY", "").strip(),
            "model": os.environ.get("RF_ANTHROPIC_MODEL", "claude-sonnet-5-5").strip() or "claude-sonnet-5-5",
            "strong": strong("anthropic"),
        },
        "openai": {
            "key": os.environ.get("OPENAI_API_KEY", "").strip(),
            "model": os.environ.get("RF_OPENAI_MODEL", "gpt-6-luna").strip() or "gpt-6-luna",
            "strong": strong("openai"),
        },
        "gemini": {
            "key": os.environ.get("GEMINI_API_KEY", "").strip(),
            "model": os.environ.get("RF_GEMINI_MODEL", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen",
            "strong": strong("gemini"),
        },
        "ollama": {
            "key": os.environ.get("OLLAMA_URL", "").strip(),
            "model": os.environ.get("RF_OLLAMA_MODEL", "llama3.1").strip() or "llama3.1",
            "strong": "",
        },
    }
    available = [name for name in ("anthropic", "openai", "gemini", "ollama") if cfg[name]["key"]]
    req_prov, is_strong = _split_choice(provider)
    if is_strong and not cfg.get(req_prov, {}).get("strong"):
        req_prov = ""  # no stronger model for this provider (Ollama): nothing to run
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
    """Report which optional LLM provider would run and all model options (without exposing secrets).

    Each provider is listed with its default model (id `openai`) and, apart from Ollama, its
    stronger model (id `openai:strong`, `strong: true`)."""
    order, cfg = _resolve_ask_order(provider)
    _, is_strong = _split_choice(provider)
    auto_order, _ = _resolve_ask_order("auto")
    all_names: list[str] = list(auto_order)
    for name in ("openai", "anthropic", "gemini", "ollama"):
        if name not in all_names:
            all_names.append(name)
    providers = [
        {"id": name, "provider": name, "model": cfg[name]["model"], "configured": bool(cfg[name]["key"]), "strong": False}
        for name in all_names
    ] + [
        {
            "id": name + STRONG_SUFFIX,
            "provider": name,
            "model": cfg[name]["strong"],
            "configured": bool(cfg[name]["key"]),
            "strong": True,
        }
        for name in all_names
        if cfg[name]["strong"]
    ]
    if not order:
        return {"has_provider": False, "provider": None, "model": None, "strong": False, "providers": providers}
    top = order[0]
    model = cfg[top]["strong"] if is_strong else cfg[top]["model"]
    return {"has_provider": True, "provider": top, "model": model, "strong": is_strong, "providers": providers}


async def synthesize_answer_optional(
    question: str,
    context_md: str,
    provider: str = "auto",
    *,
    system_prompt: str | None = None,
    max_tokens: int = 1400,
    cacheable_context: bool = False,
) -> dict[str, Any]:
    """Optional LLM synthesis if the user configured an API key or Ollama; otherwise returns handoff mode.

    `provider` is `auto`, a provider (`openai`) for its default model, or `openai:strong` for its
    stronger model, which gets a larger output cap (room to reason) and a longer timeout."""
    order, cfg = _resolve_ask_order(provider)
    req_prov, strong = _split_choice(provider)
    if not order:
        if req_prov != "auto" and any(cfg[n]["key"] for n in cfg):
            return {"mode": "handoff", "answer": None, "provider": req_prov, "error": f"Provider '{req_prov}' is not configured in .env."}
        return {"mode": "handoff", "answer": None, "provider": None}
    if strong:
        max_tokens = max(max_tokens, STRONG_MAX_TOKENS)

    def model_for(name: str) -> str:
        return cfg[name]["strong"] if strong else cfg[name]["model"]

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
    async with httpx.AsyncClient(timeout=STRONG_ASK_TIMEOUT_S if strong else ASK_TIMEOUT_S) as client:
        for chosen in order:
            try:
                if chosen == "anthropic" and cfg["anthropic"]["key"]:
                    anthropic_key = cfg["anthropic"]["key"]
                    model = model_for("anthropic")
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
                    headers = {
                        "x-api-key": anthropic_key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    }
                    body: dict[str, Any] = {
                        "model": model,
                        "max_tokens": max_tokens,
                        "system": sys_prompt,
                        "messages": anth_messages,
                    }
                    if strong and model in _ANTHROPIC_EFFORT_MODELS:
                        # These models always think: `high` effort for hard questions, and a refused
                        # request is retried on a fallback model instead of failing.
                        body["output_config"] = {"effort": "high"}
                        body["fallbacks"] = "default"
                        headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
                    r = await client.post("https://api.anthropic.com/v1/messages", headers=headers, json=body)
                    if r.status_code >= 400:
                        errors.append(f"anthropic ({model}): {_err_msg(r)}")
                        continue
                    data = r.json()
                    # Thinking blocks come first on models that think; the answer is the text blocks.
                    text = "".join(b.get("text", "") for b in data.get("content") or [] if b.get("type") == "text")
                    if data.get("stop_reason") == "refusal" or not text.strip():
                        errors.append(f"anthropic ({model}): no answer (stop reason: {data.get('stop_reason')})")
                        continue
                    return {"mode": "synthesized", "answer": text, "provider": f"anthropic ({model})"}

                if chosen == "openai" and cfg["openai"]["key"]:
                    openai_key = cfg["openai"]["key"]
                    model = model_for("openai")
                    if strong:
                        # The flagship models are served through the Responses API.
                        from backend.ingest.primers import _text as _response_text

                        r = await client.post(
                            "https://api.openai.com/v1/responses",
                            headers={"Authorization": f"Bearer {openai_key}"},
                            json={
                                "model": model,
                                "instructions": sys_prompt,
                                "input": user_prompt,
                                "max_output_tokens": max_tokens,
                            },
                        )
                        if r.status_code >= 400:
                            errors.append(f"openai ({model}): {_err_msg(r)}")
                            continue
                        data = r.json()
                        text = _response_text("openai", data)
                        if not text.strip():
                            why = (data.get("incomplete_details") or {}).get("reason") or data.get("status")
                            errors.append(f"openai ({model}): no answer ({why})")
                            continue
                        return {"mode": "synthesized", "answer": text, "provider": f"openai ({model})"}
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
                    choice = r.json()["choices"][0]
                    text = (choice.get("message") or {}).get("content") or ""
                    if not text.strip():
                        errors.append(f"openai ({model}): no answer ({choice.get('finish_reason')})")
                        continue
                    return {"mode": "synthesized", "answer": text, "provider": f"openai ({model})"}

                if chosen == "gemini" and cfg["gemini"]["key"]:
                    gemini_key = cfg["gemini"]["key"]
                    primary = model_for("gemini")
                    # A busy or missing default model falls back to Flash; the stronger one does not,
                    # since a Flash answer would not be what you asked for.
                    fallback = [] if strong or primary == "gemini-3.8-flash" else ["gemini-3.8-flash"]
                    candidates = [primary] + fallback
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
                        cand = (r.json().get("candidates") or [{}])[0]
                        parts = (cand.get("content") or {}).get("parts") or []
                        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                        if not text.strip():
                            last_err = f"gemini ({model}): no answer ({cand.get('finishReason')})"
                            break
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
