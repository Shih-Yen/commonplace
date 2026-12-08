"""Helper utilities: BibTeX formatting, safe SQLite backup, PDF figure extraction, and optional LLM Q&A."""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from backend.config import BACKUP_DIR, CONFIG_DIR, DB_PATH, ICLOUD_BACKUP_DIR, IMAGES_DIR, PDF_DIR


def format_bibtex(paper: sqlite3.Row | dict[str, Any]) -> str:
    authors = (paper["authors"] or "Unknown").strip()
    first_author = re.sub(r"[^a-zA-Z]", "", authors.split(",")[0].split()[-1]) if authors else "paper"
    year = (paper["pub_date"] or paper["date_added"] or "2026")[:4]
    title_words = re.findall(r"[a-zA-Z0-9]+", (paper["title"] or "").lower())
    stop = {"a", "an", "the", "of", "for", "in", "on", "to", "with", "and", "by", "from"}
    kw = next((w for w in title_words if w not in stop and len(w) > 2), "paper")
    cite_key = f"{first_author.lower()}{year}{kw}"

    venue = (paper["venue"] or "").strip()
    is_arxiv = bool(paper["arxiv_id"]) and (not venue or venue.lower() == "arxiv")
    entry_type = "misc" if is_arxiv else "article"

    lines = [f"@{entry_type}{{{cite_key},"]
    lines.append(f'  title = {{{paper["title"]}}},')
    if authors:
        lines.append(f'  author = {{{authors.replace(", ", " and ")}}},')
    lines.append(f"  year = {{{year}}},")
    if venue and not is_arxiv:
        lines.append(f"  journal = {{{venue}}},")
    if paper["arxiv_id"]:
        lines.append(f'  eprint = {{{paper["arxiv_id"]}}},')
        lines.append("  archivePrefix = {arXiv},")
    if paper["doi"]:
        lines.append(f'  doi = {{{paper["doi"]}}},')
    if paper["url"]:
        lines.append(f'  url = {{{paper["url"]}}},')
    lines.append("}")
    return "\n".join(lines)


def extract_pdf_figures(pdf_path: Path, slug: str, max_figs: int = 2) -> list[str]:
    """Extract up to max_figs meaningful raster figures from a PDF via PyMuPDF."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return []

    out_dir = IMAGES_DIR / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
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


async def synthesize_answer_optional(question: str, context_md: str, provider: str = "auto") -> dict[str, Any]:
    """Optional LLM synthesis if the user configured an API key or Ollama; otherwise returns handoff mode."""
    from dotenv import load_dotenv
    from backend.config import ROOT_DIR

    load_dotenv(ROOT_DIR / ".env", override=True)
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    ollama_url = os.environ.get("OLLAMA_URL", "").strip()

    chosen = provider
    if chosen == "auto":
        if anthropic_key:
            chosen = "anthropic"
        elif openai_key:
            chosen = "openai"
        elif gemini_key:
            chosen = "gemini"
        elif ollama_url:
            chosen = "ollama"
        else:
            return {"mode": "handoff", "answer": None, "provider": None}

    system_prompt = (
        "You are a technical medical-AI research librarian. Answer the user's question strictly using the provided "
        "retrieved papers and concepts from their personal library. Cite papers by their exact `[slug]` and bold key "
        "numbers. State gaps or contradictions honestly. Keep it concise and dense (NeurIPS/MICCAI level)."
    )
    user_prompt = f"Question: {question}\n\nRetrieved Library Context:\n{context_md}"

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            if chosen == "anthropic" and anthropic_key:
                r = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": anthropic_key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": os.environ.get("RF_ANTHROPIC_MODEL", "claude-sonnet-4-20250514"),
                        "max_tokens": 1400,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": user_prompt}],
                    },
                )
                r.raise_for_status()
                text = r.json()["content"][0]["text"]
                return {"mode": "synthesized", "answer": text, "provider": "anthropic"}

            if chosen == "openai" and openai_key:
                r = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {openai_key}"},
                    json={
                        "model": os.environ.get("RF_OPENAI_MODEL", "gpt-4o-mini"),
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
                r.raise_for_status()
                text = r.json()["choices"][0]["message"]["content"]
                return {"mode": "synthesized", "answer": text, "provider": "openai"}

            if chosen == "gemini" and gemini_key:
                primary = os.environ.get("RF_GEMINI_MODEL", "gemini-4-hydrogen")
                candidates = [primary] + (["gemini-3.8-flash"] if primary != "gemini-3.8-flash" else [])
                last_resp = None
                for model in candidates:
                    r = await client.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                        headers={"x-goog-api-key": gemini_key, "Content-Type": "application/json"},
                        json={
                            "systemInstruction": {"parts": [{"text": system_prompt}]},
                            "contents": [{"parts": [{"text": user_prompt}]}],
                        },
                    )
                    last_resp = r
                    if r.status_code == 429 and model != candidates[-1]:
                        continue
                    r.raise_for_status()
                    text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return {"mode": "synthesized", "answer": text, "provider": f"gemini ({model})"}
                if last_resp is not None:
                    last_resp.raise_for_status()

            if chosen == "ollama" and ollama_url:
                r = await client.post(
                    f"{ollama_url.rstrip('/')}/api/chat",
                    json={
                        "model": os.environ.get("RF_OLLAMA_MODEL", "llama3.1"),
                        "stream": False,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
                r.raise_for_status()
                text = r.json()["message"]["content"]
                return {"mode": "synthesized", "answer": text, "provider": "ollama"}
    except Exception as e:
        return {"mode": "handoff", "answer": None, "provider": chosen, "error": str(e)}

    return {"mode": "handoff", "answer": None, "provider": None}
