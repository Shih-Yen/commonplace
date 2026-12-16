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


# The reader's Ask: the models its Model menu offers for each provider. RF_<PROVIDER>_MODEL picks
# the provider's default (what Auto and the provider's first entry use); RF_<PROVIDER>_MORE_MODELS
# adds others, comma-separated (say gpt-6.3-astra or claude-opus-5-5). The built-in lists hold the
# light and mid-tier models; the flagships cost several times more per question.
DEFAULT_ASK_MODELS = {
    "openai": "gpt-6.1-terra",
    "anthropic": "claude-sonnet-5-5",
    "gemini": "gemini-4-hydrogen",
    "ollama": "llama3.1",
}
ASK_MENU_MODELS = {  # cheapest first
    "openai": ["gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol"],
    "anthropic": ["claude-sonnet-5-5"],
    "gemini": ["gemini-4-hydrogen", "gemini-4-neon"],
    "ollama": [],
}
ASK_PROVIDERS = ("anthropic", "openai", "gemini", "ollama")
ASK_TIMEOUT_S = 180.0
# Reasoning and thinking tokens count against the output cap, so leave room; the prompt keeps the
# answer itself short, and only the tokens used are billed.
ASK_MAX_OUTPUT_TOKENS = 16000
# Anthropic models that take the server-side fallback, which retries a refused request elsewhere.
_ANTHROPIC_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
GEMINI_BUSY_FALLBACK = "gemini-3.8-flash"


def _split_choice(choice: str) -> tuple[str, str | None]:
    """'openai' → ('openai', None: its default model); 'openai:gpt-6.2-sol' → ('openai', 'gpt-6.2-sol')."""
    c = (choice or "auto").strip()
    name, _, model = c.partition(":")
    return name.strip().lower(), (model.strip() or None)


def _resolve_ask_order(provider: str = "auto") -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Which configured providers to try, in order, and each one's key, default model and menu models.

    `provider` is `auto`, a provider name, or `provider:model` for a model on its menu; a model that
    is not on the menu runs nothing."""
    from dotenv import load_dotenv
    from backend.config import ROOT_DIR

    load_dotenv(ROOT_DIR / ".env", override=True)
    key_env = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY", "ollama": "OLLAMA_URL"}
    cfg: dict[str, dict[str, Any]] = {}
    for name in ASK_PROVIDERS:
        up = name.upper()
        default = os.environ.get(f"RF_{up}_MODEL", "").strip() or DEFAULT_ASK_MODELS[name]
        more = [m.strip() for m in os.environ.get(f"RF_{up}_MORE_MODELS", "").split(",") if m.strip()]
        models = list(dict.fromkeys(ASK_MENU_MODELS[name] + more))
        if default not in models:
            models.insert(0, default)
        cfg[name] = {"key": os.environ.get(key_env[name], "").strip(), "model": default, "models": models}
    available = [name for name in ASK_PROVIDERS if cfg[name]["key"]]
    req_prov, req_model = _split_choice(provider)
    env_pref = os.environ.get("RF_ASK_PROVIDER", "").strip().lower()
    if req_prov != "auto":
        ok = req_prov in available and (req_model is None or req_model in cfg[req_prov]["models"])
        order = [req_prov] if ok else []
    else:
        order = list(available)
        if env_pref in order:
            order.remove(env_pref)
            order.insert(0, env_pref)
    return order, cfg


def get_ask_provider_status(provider: str = "auto") -> dict[str, Any]:
    """Report which optional LLM would run and every model on the menu (without exposing secrets).

    Each model is listed under its provider: the default as `openai`, the others as
    `openai:<model>`. A provider without a key is listed with its models, marked not configured."""
    order, cfg = _resolve_ask_order(provider)
    _, req_model = _split_choice(provider)
    auto_order, _ = _resolve_ask_order("auto")
    all_names: list[str] = list(auto_order)
    for name in ("openai", "anthropic", "gemini", "ollama"):
        if name not in all_names:
            all_names.append(name)
    providers = [
        {
            "id": name if model == cfg[name]["model"] else f"{name}:{model}",
            "provider": name,
            "model": model,
            "configured": bool(cfg[name]["key"]),
            "default": model == cfg[name]["model"],
        }
        for name in all_names
        for model in cfg[name]["models"]
    ]
    if not order:
        return {"has_provider": False, "provider": None, "model": None, "providers": providers}
    top = order[0]
    return {"has_provider": True, "provider": top, "model": req_model or cfg[top]["model"], "providers": providers}

# Web search in the reader's Ask (off unless asked for): each provider's own server-side search
# tool, which the model calls when the paper does not cover something. Every search is billed on
# top of tokens, so Anthropic's is capped per question. Ollama stays paper-only.
WEB_ASK_TIMEOUT_S = 300.0
WEB_MAX_SEARCHES = 5
WEB_MAX_SOURCES = 12
MAX_PAUSE_RESUMES = 4
# Claude models that take the web search tool with dynamic filtering; older ones get the basic one.
_ANTHROPIC_DYNAMIC_WEB = re.compile(r"^claude-(fable|mythos|opus-5|sonnet-5|haiku-5|opus-4-[678]|sonnet-4-6)")


def _anthropic_web_tool(model: str) -> dict[str, Any]:
    kind = "web_search_20260318" if _ANTHROPIC_DYNAMIC_WEB.match(model) else "web_search_20250305"
    return {"type": kind, "name": "web_search", "max_uses": WEB_MAX_SEARCHES}


def _add_source(sources: list[dict[str, str]], url: Any, title: Any) -> None:
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")) or len(sources) >= WEB_MAX_SOURCES:
        return
    if any(s["url"] == url for s in sources):
        return
    sources.append({"url": url, "title": str(title or "").strip()[:200]})


def _anthropic_sources(blocks: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The pages Claude cited; if it cited none, the pages its searches returned."""
    cited: list[dict[str, str]] = []
    for b in blocks:
        if b.get("type") == "text":
            for c in b.get("citations") or []:
                if c.get("type") == "web_search_result_location":
                    _add_source(cited, c.get("url"), c.get("title"))
    if cited:
        return cited
    found: list[dict[str, str]] = []
    for b in blocks:
        if b.get("type") == "web_search_tool_result" and isinstance(b.get("content"), list):
            for r in b["content"]:
                _add_source(found, r.get("url"), r.get("title"))
    return found


def _openai_sources(data: dict[str, Any]) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    for item in data.get("output") or []:
        if item.get("type") != "message":
            continue
        for c in item.get("content") or []:
            for a in c.get("annotations") or []:
                if a.get("type") == "url_citation":
                    _add_source(sources, a.get("url"), a.get("title"))
    return sources


def _gemini_sources(cand: dict[str, Any]) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    for chunk in (cand.get("groundingMetadata") or {}).get("groundingChunks") or []:
        web = chunk.get("web") or {}
        _add_source(sources, web.get("uri"), web.get("title"))
    return sources


# Follow-up questions in the reader's Ask. Earlier exchanges ride after the paper, so the paper
# stays a stable, cacheable prefix. OpenAI compacts a long conversation itself (server-side
# compaction on the Responses API); for the other providers the oldest exchanges are left out
# when the paper and the conversation no longer fit the Ask budget.
def _exchanges(history: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for h in history or []:
        q, a = str(h.get("question") or "").strip(), str(h.get("answer") or "").strip()
        if q and a:
            out.append({"question": q, "answer": a})
    return out


def _fit_history(history: list[dict[str, str]], budget_tokens: int | None) -> tuple[list[dict[str, str]], int]:
    """The most recent exchanges that fit the budget, oldest first, and how many were left out."""
    if budget_tokens is None:
        return history, 0
    from backend.pdf.page_text import estimate_tokens

    kept: list[dict[str, str]] = []
    used = 0
    for h in reversed(history):
        cost = estimate_tokens(h["question"]) + estimate_tokens(h["answer"]) + 8
        if used + cost > budget_tokens:
            break
        kept.append(h)
        used += cost
    kept.reverse()
    return kept, len(history) - len(kept)


def _is_compaction_item(item: Any) -> bool:
    kind = str(item.get("type") or "") if isinstance(item, dict) else ""
    return kind.startswith("compaction") and kind != "compaction_trigger"


async def synthesize_answer_optional(
    question: str,
    context_md: str,
    provider: str = "auto",
    *,
    system_prompt: str | None = None,
    max_tokens: int = ASK_MAX_OUTPUT_TOKENS,
    cacheable_context: bool = False,
    web: bool = False,
    history: list[dict[str, Any]] | None = None,
    history_budget: int | None = None,
    compaction: dict[str, Any] | None = None,
    compact_threshold: int | None = None,
) -> dict[str, Any]:
    """Optional LLM synthesis if the user configured an API key or Ollama; otherwise returns handoff mode.

    `provider` is `auto` (each configured provider's default model, in order), a provider, or
    `provider:model` for another model on that provider's menu. With `web`, the model may search
    the web with its provider's search tool, and the pages it used come back as `sources`.

    `history` holds earlier exchanges ({question, answer}, oldest first) for a follow-up. OpenAI
    gets them all and compacts past `compact_threshold` tokens, returning a `compaction` state to
    send back next time; other providers get the most recent ones that fit `history_budget`."""
    order, cfg = _resolve_ask_order(provider)
    req_prov, req_model = _split_choice(provider)
    if not order:
        if req_model and req_prov in cfg and cfg[req_prov]["key"]:
            return {"mode": "handoff", "answer": None, "provider": req_prov,
                    "error": f"Model '{req_model}' is not on the {req_prov} menu (RF_{req_prov.upper()}_MORE_MODELS adds it)."}
        if req_prov != "auto" and any(cfg[n]["key"] for n in cfg):
            return {"mode": "handoff", "answer": None, "provider": req_prov, "error": f"Provider '{req_prov}' is not configured in .env."}
        return {"mode": "handoff", "answer": None, "provider": None}

    def model_for(name: str) -> str:
        return req_model or cfg[name]["model"]

    exchanges = _exchanges(history)
    fitted, dropped_for_fit = _fit_history(exchanges, history_budget)

    def done(
        text: str,
        name: str,
        model: str,
        sources: list[dict[str, str]] | None = None,
        *,
        used: int | None = None,
        dropped: int | None = None,
        compaction_state: dict[str, Any] | None = None,
        compacted: bool = False,
    ) -> dict[str, Any]:
        return {
            "mode": "synthesized",
            "answer": text,
            "provider": f"{name} ({model})",
            "sources": sources or [],
            "history_used": len(fitted) if used is None else used,
            "history_dropped": dropped_for_fit if dropped is None else dropped,
            "compaction": compaction_state,
            "compacted": compacted,
        }

    def chat_turns(user_first: str) -> list[tuple[str, str]]:
        """(role, text) turns: the earlier exchanges that fit, then the new question."""
        turns: list[tuple[str, str]] = []
        for h in fitted:
            turns += [("user", f"Question: {h['question']}"), ("assistant", h["answer"])]
        turns.append(("user", user_first))
        return turns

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
    async with httpx.AsyncClient(timeout=WEB_ASK_TIMEOUT_S if web else ASK_TIMEOUT_S) as client:
        for chosen in order:
            try:
                if chosen == "anthropic" and cfg["anthropic"]["key"]:
                    anthropic_key = cfg["anthropic"]["key"]
                    model = model_for("anthropic")
                    if cacheable_context:
                        turns = chat_turns(f"Question: {question}")
                        anth_messages: list[dict[str, Any]] = [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": context_md, "cache_control": {"type": "ephemeral"}},
                                    {"type": "text", "text": turns[0][1]},
                                ],
                            }
                        ] + [{"role": role, "content": text} for role, text in turns[1:]]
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
                    if model in _ANTHROPIC_FALLBACK_MODELS:
                        body["fallbacks"] = "default"
                        headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
                    if web:
                        body["tools"] = [_anthropic_web_tool(model)]
                    blocks: list[dict[str, Any]] = []
                    data: dict[str, Any] = {}
                    failed = False
                    for _ in range(MAX_PAUSE_RESUMES + 1):
                        r = await client.post("https://api.anthropic.com/v1/messages", headers=headers, json=body)
                        if r.status_code >= 400:
                            errors.append(f"anthropic ({model}): {_err_msg(r)}")
                            failed = True
                            break
                        data = r.json()
                        blocks.extend(data.get("content") or [])
                        if data.get("stop_reason") != "pause_turn":
                            break
                        # The server-side search loop paused: send its turn back unchanged to resume
                        # (with the container its search filtering ran in).
                        body["messages"] = body["messages"] + [{"role": "assistant", "content": data.get("content") or []}]
                        container = (data.get("container") or {}).get("id")
                        if container:
                            body["container"] = container
                    if failed:
                        continue
                    # Models that think put thinking blocks first; the answer is the text blocks.
                    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
                    stop = data.get("stop_reason")
                    if stop in ("refusal", "pause_turn") or not text.strip():
                        errors.append(f"anthropic ({model}): no answer (stop reason: {stop})")
                        continue
                    return done(text, "anthropic", model, _anthropic_sources(blocks) if web else [])

                if chosen == "openai" and cfg["openai"]["key"]:
                    # The GPT-6 models are documented on the Responses API (as the primer uses it).
                    from backend.ingest.primers import _text as _response_text

                    openai_key = cfg["openai"]["key"]
                    model = model_for("openai")
                    # A compaction from an earlier answer by this model stands in for the exchanges it covers.
                    covered_raw = compaction.get("covered") if isinstance(compaction, dict) else None
                    state = compaction if (
                        isinstance(compaction, dict)
                        and compaction.get("provider") == "openai"
                        and compaction.get("model") == model
                        and isinstance(compaction.get("item"), dict)
                        and isinstance(covered_raw, int)
                        and 0 <= covered_raw <= len(exchanges)
                    ) else None
                    covered = int(state["covered"]) if state else 0

                    def oa_input(hist: list[dict[str, str]], with_state: bool) -> Any:
                        if not cacheable_context:
                            return user_prompt
                        # The compaction item first (the server reads nothing before it), then the
                        # paper verbatim, then the exchanges since, then the new question.
                        items: list[dict[str, Any]] = [state["item"]] if (with_state and state) else []
                        items.append({"role": "user", "content": f"Context:\n{context_md}"})
                        for h in hist:
                            items.append({"role": "user", "content": f"Question: {h['question']}"})
                            items.append({"role": "assistant", "content": h["answer"]})
                        items.append({"role": "user", "content": f"Question: {question}"})
                        return items

                    oa_body: dict[str, Any] = {
                        "model": model,
                        "instructions": sys_prompt,
                        "input": oa_input(exchanges[covered:], True),
                        "max_output_tokens": max_tokens,
                        "store": False,
                    }
                    if web:
                        oa_body["tools"] = [{"type": "web_search"}]
                    sent_verbatim, dropped_here = len(exchanges) - covered, 0
                    if cacheable_context and exchanges and compact_threshold:
                        oa_body["context_management"] = [
                            {"type": "compaction", "compact_threshold": max(1000, int(compact_threshold))}
                        ]
                    r = await client.post(
                        "https://api.openai.com/v1/responses",
                        headers={"Authorization": f"Bearer {openai_key}"},
                        json=oa_body,
                    )
                    if r.status_code == 400 and "context_management" in oa_body and re.search(
                        r"context_management|compact", r.text, re.I
                    ):
                        # This model or account does not take compaction: leave out the oldest
                        # exchanges instead, as for the other providers.
                        oa_body.pop("context_management")
                        oa_body["input"] = oa_input(fitted, False)
                        state, sent_verbatim, dropped_here = None, len(fitted), dropped_for_fit
                        r = await client.post(
                            "https://api.openai.com/v1/responses",
                            headers={"Authorization": f"Bearer {openai_key}"},
                            json=oa_body,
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
                    new_items = [o for o in data.get("output") or [] if _is_compaction_item(o)]
                    if new_items:
                        # Covers every earlier exchange; this one is sent verbatim next time.
                        new_state: dict[str, Any] | None = {
                            "provider": "openai", "model": model, "item": new_items[-1], "covered": len(exchanges),
                        }
                    else:
                        new_state = state
                    return done(
                        text, "openai", model, _openai_sources(data) if web else [],
                        used=sent_verbatim, dropped=dropped_here, compaction_state=new_state, compacted=bool(new_items),
                    )

                if chosen == "gemini" and cfg["gemini"]["key"]:
                    gemini_key = cfg["gemini"]["key"]
                    primary = model_for("gemini")
                    # A busy or missing default model falls back to Flash; a model you picked does
                    # not, since a Flash answer would not be what you asked for.
                    fallback = [] if req_model or primary == GEMINI_BUSY_FALLBACK else [GEMINI_BUSY_FALLBACK]
                    candidates = [primary] + fallback
                    if cacheable_context:
                        turns = chat_turns(f"Question: {question}")
                        gm_contents: list[dict[str, Any]] = [
                            {"role": "user", "parts": [{"text": f"Context:\n{context_md}\n\n{turns[0][1]}"}]}
                        ] + [
                            {"role": "model" if role == "assistant" else "user", "parts": [{"text": text}]}
                            for role, text in turns[1:]
                        ]
                    else:
                        gm_contents = [{"parts": [{"text": user_prompt}]}]
                    gm_body: dict[str, Any] = {
                        "systemInstruction": {"parts": [{"text": sys_prompt}]},
                        "contents": gm_contents,
                        "generationConfig": {"maxOutputTokens": max_tokens},
                    }
                    if web:
                        gm_body["tools"] = [{"google_search": {}}]
                    last_err = ""
                    for model in candidates:
                        r = await client.post(
                            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                            headers={"x-goog-api-key": gemini_key, "Content-Type": "application/json"},
                            json=gm_body,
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
                        return done(text, "gemini", model, _gemini_sources(cand) if web else [])
                    if last_err:
                        errors.append(last_err)
                        continue

                if chosen == "ollama" and cfg["ollama"]["key"]:
                    # A local model has no web search: it answers from the paper even with web on.
                    ollama_url = cfg["ollama"]["key"]
                    model = model_for("ollama")
                    if cacheable_context:
                        turns = chat_turns(f"Question: {question}")
                        ol_messages = [{"role": "user", "content": f"Context:\n{context_md}\n\n{turns[0][1]}"}] + [
                            {"role": role, "content": text} for role, text in turns[1:]
                        ]
                    else:
                        ol_messages = [{"role": "user", "content": user_prompt}]
                    payload: dict[str, Any] = {
                        "model": model,
                        "stream": False,
                        "messages": [{"role": "system", "content": sys_prompt}] + ol_messages,
                    }
                    num_ctx_raw = os.environ.get("RF_OLLAMA_NUM_CTX", "").strip()
                    if num_ctx_raw.isdigit() and int(num_ctx_raw) > 0:
                        payload["options"] = {"num_ctx": int(num_ctx_raw)}
                    r = await client.post(f"{ollama_url.rstrip('/')}/api/chat", json=payload)
                    if r.status_code >= 400:
                        errors.append(f"ollama ({model}): {_err_msg(r)}")
                        continue
                    return done(r.json()["message"]["content"], "ollama", model)
            except Exception as e:
                errors.append(f"{chosen}: {str(e)[:200]}")

    return {
        "mode": "handoff",
        "answer": None,
        "provider": order[0] if order else None,
        "error": " | ".join(errors) if errors else None,
        "sources": [],
        "history_used": 0,
        "history_dropped": 0,
        "compaction": None,
        "compacted": False,
    }
