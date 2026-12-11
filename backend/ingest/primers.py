"""Topic primers: a short, source-grounded introduction to each topic (Roadmap: Topic Primers).

Two ways to get one:

* **Daily agent run (default, no API cost).** Topics wait in a queue (``topic_primers.status =
  'queued'``). The scheduled deep-read sweep asks the coding agent to write up to 2 primers per run
  with ``skills/topic-primer/SKILL.md``: it reads ``./rf primer-context``, researches 2–3 vetted
  sources on the web and saves with ``./rf save-primer``. Topics created in the app are queued
  automatically; promoting an Emerging Signal carries its primer over.
* **Synthesize Primer Now.** One call to a heavier API model with web search: by default the newest
  ``gpt-6.x-sol`` on OpenAI, else the newest ``gemini-x-neon`` on Gemini (``RF_PRIMER_PROVIDER``,
  ``RF_PRIMER_OPENAI_MODEL``, ``RF_PRIMER_GEMINI_MODEL`` and ``RF_PRIMER_ANTHROPIC_MODEL`` change
  this). Links in the answer are checked and dead ones unlinked before it is saved.

Either way, ``[[slug]]`` references to papers that are not in the library are unlinked on save.
"""
from __future__ import annotations

import ipaddress
import os
import re
import sqlite3
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

PRIMER_GUIDE = """\
Write a primer for the research topic below: a calm, ~2-minute introduction (400–650 words) for a
researcher who is new to the topic or coming back to it. Use exactly this Markdown structure:

## In two minutes
One or two short paragraphs: what the topic is about, the core problem, and why it is moving now.

## Mental models
3–5 bullets, each one idea that makes the field easier to think about.

## Core trade-offs
3–4 bullets on the tensions people in the field argue about.

## Why it matters to your work
2–4 sentences tied to the topic's description and scope, and to the reader's research plans when
they are relevant.

## Start here in your library
3–5 bullets: `[[paper-slug]]` — one line on why to read it first. Use only slugs from the list of
library papers below; never invent one.

## Explainers worth your time
3–5 bullets: `[Title](https://…)` — who made it (author, lab or course) and what it gives you
(visual intuition, a lecture, a tutorial, the landmark paper). Prefer the authors' own blog posts or
lab pages, university lecture notes or videos, and landmark papers. Include only links you opened
and checked.

## Sources
2–3 bullets: the vetted sources this primer draws on, as `[Title](https://…)` — author or lab, year.

Rules: ground every claim in those sources or in the library papers; no generic filler, hype or
invented numbers; plain prose; no top-level title (the app shows the topic name)."""

NO_WEB_NOTE = (
    "You have no web access in this run. Leave out the 'Explainers worth your time' and 'Sources' "
    "sections rather than guessing links, and ground the primer in the library papers listed."
)

DEFAULT_PRIMER_MODELS = {
    "openai": "gpt-6.x-sol",
    "gemini": "gemini-x-neon",
    "anthropic": "claude-opus-5-5",
}
_MODEL_ENV = {
    "openai": "RF_PRIMER_OPENAI_MODEL",
    "gemini": "RF_PRIMER_GEMINI_MODEL",
    "anthropic": "RF_PRIMER_ANTHROPIC_MODEL",
}
# Used in this order when RF_PRIMER_PROVIDER is not set. Anthropic only when chosen explicitly.
DEFAULT_PROVIDER_ORDER = ("openai", "gemini")
SYNTH_TIMEOUT_S = 300.0
MIN_PRIMER_CHARS = 200
MAX_PRIMER_CHARS = 20000

_WIKI = re.compile(r"\[\[([^\]|#]+)(?:\|([^\]]*))?\]\]")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


class PrimerError(RuntimeError):
    """A primer could not be written; the message is shown to the user."""


class PrimerConfigError(PrimerError):
    """Synthesize Primer Now is not set up (no API key for the chosen provider)."""


# --------------------------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------------------------
def _topic(conn: sqlite3.Connection, slug: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM topics WHERE slug = ?", (slug,)).fetchone()
    if not row:
        raise PrimerError(f"No topic called '{slug}'.")
    return row


def get_primer(conn: sqlite3.Connection, slug: str) -> dict[str, Any]:
    t = _topic(conn, slug)
    row = conn.execute("SELECT * FROM topic_primers WHERE topic_id = ?", (t["id"],)).fetchone()
    base = {"topic_slug": t["slug"], "topic_name": t["name"]}
    if not row:
        return {**base, "status": "none", "primer_md": "", "source": "", "model": "", "queued": False,
                "queued_at": "", "generated_at": "", "last_error": ""}
    has_text = bool((row["primer_md"] or "").strip())
    return {
        **base,
        "status": "ready" if has_text else ("queued" if row["status"] == "queued" else "none"),
        "queued": row["status"] == "queued",
        "primer_md": row["primer_md"] or "",
        "source": row["source"] or "",
        "model": row["model"] or "",
        "queued_at": row["queued_at"] or "",
        "generated_at": row["generated_at"] or "",
        "last_error": row["last_error"] or "",
    }


def queue_primer(conn: sqlite3.Connection, slug: str) -> dict[str, Any]:
    """Queue a topic for the daily agent run (also to refresh an existing primer)."""
    t = _topic(conn, slug)
    conn.execute(
        """
        INSERT INTO topic_primers (topic_id, status, queued_at, updated_at)
        VALUES (?, 'queued', datetime('now'), datetime('now'))
        ON CONFLICT(topic_id) DO UPDATE SET status = 'queued', queued_at = datetime('now'),
            last_error = '', updated_at = datetime('now')
        """,
        (t["id"],),
    )
    conn.commit()
    return get_primer(conn, slug)


def cancel_primer_queue(conn: sqlite3.Connection, slug: str) -> dict[str, Any]:
    t = _topic(conn, slug)
    row = conn.execute("SELECT primer_md FROM topic_primers WHERE topic_id = ?", (t["id"],)).fetchone()
    if row and (row["primer_md"] or "").strip():
        conn.execute(
            "UPDATE topic_primers SET status = 'ready', queued_at = '', updated_at = datetime('now') WHERE topic_id = ?",
            (t["id"],),
        )
    elif row:
        conn.execute("DELETE FROM topic_primers WHERE topic_id = ?", (t["id"],))
    conn.commit()
    return get_primer(conn, slug)


def queue_missing_primers(conn: sqlite3.Connection) -> list[str]:
    """Queue every active topic that has no primer and is not queued yet."""
    rows = conn.execute(
        """
        SELECT t.slug FROM topics t LEFT JOIN topic_primers tp ON tp.topic_id = t.id
        WHERE t.is_active = 1 AND COALESCE(t.is_archived, 0) = 0
          AND (tp.topic_id IS NULL OR (tp.status != 'queued' AND COALESCE(tp.primer_md, '') = ''))
        ORDER BY t.sort_order ASC, t.id ASC
        """
    ).fetchall()
    for r in rows:
        queue_primer(conn, r["slug"])
    return [r["slug"] for r in rows]


def queued_primers(conn: sqlite3.Connection, limit: int = 2) -> list[dict[str, Any]]:
    """Topics waiting for the daily agent run, oldest request first."""
    rows = conn.execute(
        """
        SELECT t.slug, t.name, tp.queued_at, COALESCE(tp.primer_md, '') != '' AS has_primer
        FROM topic_primers tp JOIN topics t ON t.id = tp.topic_id
        WHERE tp.status = 'queued' AND COALESCE(t.is_archived, 0) = 0
        ORDER BY tp.queued_at ASC, t.id ASC LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [{"slug": r["slug"], "name": r["name"], "queued_at": r["queued_at"], "refresh": bool(r["has_primer"])} for r in rows]


def clean_primer_markdown(conn: sqlite3.Connection, md: str) -> tuple[str, list[str]]:
    """Drop a leading `# Title`, and unlink `[[slug]]` references to papers not in the library."""
    text = (md or "").strip()
    lines = text.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and re.match(r"^#\s+\S", lines[0]):
        lines.pop(0)
    text = "\n".join(lines).strip()

    slugs = {m.group(1).strip() for m in _WIKI.finditer(text)}
    known: set[str] = set()
    if slugs:
        ph = ",".join("?" for _ in slugs)
        known = {r[0] for r in conn.execute(f"SELECT slug FROM papers WHERE slug IN ({ph})", list(slugs))}
    missing = sorted(slugs - known)

    def _fix(m: re.Match[str]) -> str:
        slug, label = m.group(1).strip(), (m.group(2) or "").strip()
        if slug in known:
            return m.group(0)
        return label or slug

    return _WIKI.sub(_fix, text), missing


def save_primer(
    conn: sqlite3.Connection, slug: str, primer_md: str, *, source: str = "agent", model: str = ""
) -> dict[str, Any]:
    t = _topic(conn, slug)
    text, unknown = clean_primer_markdown(conn, primer_md)
    if len(text) < MIN_PRIMER_CHARS:
        raise PrimerError(f"The primer is too short ({len(text)} characters); expected a ~2-minute read.")
    if len(text) > MAX_PRIMER_CHARS:
        raise PrimerError(f"The primer is too long ({len(text)} characters; the limit is {MAX_PRIMER_CHARS}).")
    conn.execute(
        """
        INSERT INTO topic_primers (topic_id, status, primer_md, source, model, generated_at, queued_at, last_error, updated_at)
        VALUES (?, 'ready', ?, ?, ?, datetime('now'), '', '', datetime('now'))
        ON CONFLICT(topic_id) DO UPDATE SET status = 'ready', primer_md = excluded.primer_md,
            source = excluded.source, model = excluded.model, generated_at = excluded.generated_at,
            queued_at = '', last_error = '', updated_at = datetime('now')
        """,
        (t["id"], text, source, model),
    )
    conn.commit()
    return {**get_primer(conn, slug), "unlinked_slugs": unknown}


def record_primer_error(conn: sqlite3.Connection, slug: str, message: str) -> None:
    t = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
    if not t:
        return
    conn.execute(
        "UPDATE topic_primers SET last_error = ?, updated_at = datetime('now') WHERE topic_id = ?",
        (message[:500], t["id"]),
    )
    conn.commit()


def seed_primer_from_signal(conn: sqlite3.Connection, topic_slug: str, brief_md: str) -> None:
    """A promoted Emerging Signal keeps its primer; without one, the new topic is queued."""
    if (brief_md or "").strip() and len(brief_md.strip()) >= MIN_PRIMER_CHARS:
        save_primer(conn, topic_slug, brief_md, source="emerging-signal")
    else:
        queue_primer(conn, topic_slug)


# --------------------------------------------------------------------------------------------
# Context for the writer (agent or API)
# --------------------------------------------------------------------------------------------
def primer_context(conn: sqlite3.Connection, slug: str, max_papers: int = 25) -> str:
    """Markdown with the topic, the reader's plans and the library papers a primer may cite."""
    t = _topic(conn, slug)
    lines = [f"# Topic: {t['name']}", f"Slug: {t['slug']}"]
    if (t["description"] or "").strip():
        lines.append(f"Description: {t['description'].strip()}")
    if (t["scope_guards"] or "").strip():
        lines.append(f"Scope guards: {t['scope_guards'].strip()}")
    try:
        import json

        queries = json.loads(t["seed_queries_json"] or "[]")
    except ValueError:
        queries = []
    if queries:
        lines.append("Search queries: " + "; ".join(str(q) for q in queries[:8]))

    plans = conn.execute(
        "SELECT name, description FROM research_plans WHERE is_active = 1 ORDER BY id ASC LIMIT 8"
    ).fetchall()
    if plans:
        lines += ["", "## The reader's research plans (for 'Why it matters to your work')"]
        for p in plans:
            desc = " ".join((p["description"] or "").split())[:240]
            lines.append(f"- {p['name']}" + (f": {desc}" if desc else ""))

    papers = conn.execute(
        """
        SELECT p.slug, p.title, p.venue, p.pub_date, p.confidence, p.deep_read_status, p.key_takeaway, p.summary
        FROM paper_topics pt JOIN papers p ON p.id = pt.paper_id
        WHERE pt.topic_id = ? AND COALESCE(p.is_archived, 0) = 0 AND p.user_feedback >= 0
        ORDER BY (p.deep_read_status = 'complete') DESC,
                 CASE lower(p.confidence) WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                 p.is_starred DESC, COALESCE(pt.score, 0) DESC, p.pub_date ASC
        LIMIT ?
        """,
        (t["id"], max_papers),
    ).fetchall()
    lines += ["", f"## Library papers in this topic (cite 3–5 of these as [[slug]]; {len(papers)} shown)"]
    if not papers:
        lines.append("- (none yet: leave 'Start here in your library' out)")
    for p in papers:
        meta = ", ".join(x for x in ((p["venue"] or "").strip(), (p["pub_date"] or "")[:4]) if x)
        flags = [f"confidence {p['confidence']}"] if p["confidence"] else []
        if p["deep_read_status"] == "complete":
            flags.append("deep read")
        gist = " ".join((p["key_takeaway"] or p["summary"] or "").split())[:260]
        lines.append(
            f"- [[{p['slug']}]] {p['title']}" + (f" ({meta})" if meta else "")
            + (f" [{'; '.join(flags)}]" if flags else "") + (f" — {gist}" if gist else "")
        )
    return "\n".join(lines)


def primer_prompt(conn: sqlite3.Connection, slug: str, root: str) -> str:
    """A `$0` prompt for a desktop agent to write this topic's primer now."""
    t = _topic(conn, slug)
    return (
        f'Write the Commonplace topic primer for "{t["name"]}" now.\n\n'
        f"Follow {root}/skills/topic-primer/SKILL.md for topic `{slug}`:\n"
        f"1. Run `{root}/rf primer-context --slug {slug}` for the instructions, the topic and the library papers you may cite.\n"
        "2. Research 2–3 vetted sources on the web (the authors' or labs' own posts, lecture notes or videos, landmark papers) "
        "and open every link you plan to include.\n"
        f"3. Write the primer to /tmp/rf_primer/{slug}.md in the structure the instructions give.\n"
        f"4. Save it with `{root}/rf save-primer --slug {slug} --file /tmp/rf_primer/{slug}.md`.\n"
    )


# --------------------------------------------------------------------------------------------
# Synthesize Primer Now (API)
# --------------------------------------------------------------------------------------------
def primer_provider_config() -> dict[str, Any]:
    """Which providers can write primers, in order, and the model (or model pattern) for each."""
    from backend.api.helpers import _resolve_ask_order  # loads .env

    _, cfg = _resolve_ask_order("auto")
    keys = {name: (cfg.get(name) or {}).get("key", "") for name in DEFAULT_PRIMER_MODELS}
    models = {
        name: (os.environ.get(env, "").strip() or DEFAULT_PRIMER_MODELS[name]) for name, env in _MODEL_ENV.items()
    }
    pref = os.environ.get("RF_PRIMER_PROVIDER", "").strip().lower()
    if pref in DEFAULT_PRIMER_MODELS:
        order = [pref] if keys[pref] else []
    else:
        order = [name for name in DEFAULT_PROVIDER_ORDER if keys[name]]
    return {"order": order, "models": models, "keys": keys}


def primer_status() -> dict[str, Any]:
    cfg = primer_provider_config()
    order = cfg["order"]
    return {
        "available": bool(order),
        "provider": order[0] if order else None,
        "model": cfg["models"][order[0]] if order else None,
        "providers": [{"id": n, "model": cfg["models"][n], "configured": bool(cfg["keys"][n])} for n in DEFAULT_PRIMER_MODELS],
    }


def wildcard_regex(pattern: str) -> re.Pattern[str] | None:
    """`gpt-6.x-sol` → `gpt-6-sol`, `gpt-6.1-sol`, `gpt-6.2-sol` … (newest wins); `gemini-x-neon` →
    `gemini-4-neon`, `gemini-4.5-neon` …; None for an exact model id."""
    tokens = re.split(r"([.-])", pattern.strip())
    if not any(tok in ("x", "*") for tok in tokens):
        return None
    parts: list[str] = []
    for tok in tokens:
        if tok in ("x", "*"):
            if parts and parts[-1] == re.escape("."):
                parts[-1] = r"(?:\.\d+)*"  # "6.x" also matches plain "6"
            else:
                parts.append(r"\d+(?:\.\d+)*")
        elif tok:
            parts.append(re.escape(tok))
    out = "".join(parts)
    suffix = r"(?:-(?:\d{4}-\d{2}-\d{2}|preview[\w.-]*|exp[\w.-]*|latest))?"
    return re.compile(f"^{out}{suffix}$")


def pick_model(pattern: str, available: list[str]) -> str | None:
    """Newest stable model id matching the pattern (a preview only when there is no stable one); the
    undated alias beats a dated snapshot of the same version."""
    rx = wildcard_regex(pattern)
    if rx is None:
        return pattern if pattern in available else None
    best: tuple[Any, ...] | None = None
    best_id: str | None = None
    for mid in available:
        if not rx.match(mid):
            continue
        core = re.sub(r"-(\d{4}-\d{2}-\d{2}|preview[\w.-]*|exp[\w.-]*|latest)$", "", mid)
        version = tuple(int(n) for n in re.findall(r"\d+", core))
        stable = 0 if re.search(r"-(preview|exp)", mid) else 1
        alias = 0 if re.search(r"-\d{4}-\d{2}-\d{2}$", mid) else 1
        key = (stable, version, alias)
        if best is None or key > best:
            best, best_id = key, mid
    return best_id


async def _list_models(client: httpx.AsyncClient, provider: str, key: str) -> list[str]:
    if provider == "openai":
        r = await client.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"})
        r.raise_for_status()
        return [m.get("id", "") for m in r.json().get("data", [])]
    if provider == "gemini":
        r = await client.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params={"pageSize": 1000},
            headers={"x-goog-api-key": key},
        )
        r.raise_for_status()
        return [
            (m.get("name") or "").removeprefix("models/")
            for m in r.json().get("models", [])
            if "generateContent" in (m.get("supportedGenerationMethods") or ["generateContent"])
        ]
    r = await client.get(
        "https://api.anthropic.com/v1/models",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
    )
    r.raise_for_status()
    return [m.get("id", "") for m in r.json().get("data", [])]


async def resolve_model(client: httpx.AsyncClient, provider: str, pattern: str, key: str) -> str:
    if wildcard_regex(pattern) is None:
        return pattern
    try:
        available = await _list_models(client, provider, key)
    except httpx.HTTPError as e:
        raise PrimerError(f"Could not list {provider} models to resolve '{pattern}': {e}") from e
    chosen = pick_model(pattern, available)
    if not chosen:
        raise PrimerError(
            f"No {provider} model on your account matches '{pattern}'. "
            f"Set {_MODEL_ENV[provider]} in .env to an exact model id."
        )
    return chosen


def _err(r: httpx.Response) -> str:
    try:
        body = r.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict) and err.get("message"):
            return f"HTTP {r.status_code}: {str(err['message'])[:240]}"
    except ValueError:
        pass
    return f"HTTP {r.status_code}"


async def _call(
    client: httpx.AsyncClient, provider: str, model: str, key: str, system: str, user: str, web: bool
) -> httpx.Response:
    if provider == "openai":
        body: dict[str, Any] = {"model": model, "instructions": system, "input": user, "max_output_tokens": 16000}
        if web:
            body["tools"] = [{"type": "web_search"}]
        return await client.post(
            "https://api.openai.com/v1/responses", headers={"Authorization": f"Bearer {key}"}, json=body
        )
    if provider == "gemini":
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"maxOutputTokens": 16000},
        }
        if web:
            body["tools"] = [{"google_search": {}}]
        return await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=body,
        )
    body = {"model": model, "max_tokens": 8000, "system": system, "messages": [{"role": "user", "content": user}]}
    if web:
        body["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 6}]
    return await client.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json=body,
    )


def _text(provider: str, data: dict[str, Any]) -> str:
    if provider == "openai":
        if isinstance(data.get("output_text"), str) and data["output_text"].strip():
            return data["output_text"]
        parts: list[str] = []
        for item in data.get("output") or []:
            if item.get("type") == "message":
                for c in item.get("content") or []:
                    if c.get("type") in ("output_text", "text") and c.get("text"):
                        parts.append(c["text"])
        return "".join(parts)
    if provider == "gemini":
        cands = data.get("candidates") or [{}]
        return "".join(p.get("text", "") for p in ((cands[0].get("content") or {}).get("parts") or []))
    return "".join(b.get("text", "") for b in data.get("content") or [] if b.get("type") == "text")


def _public_http_url(url: str) -> bool:
    try:
        u = urlparse(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host or host == "localhost" or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True
    return ip.is_global


async def check_links(client: httpx.AsyncClient, md: str, max_links: int = 20) -> tuple[str, list[str]]:
    """Unlink Markdown links that are clearly dead (404/410, no such host, local addresses).
    Sites that refuse robots (401/403/429 …) are kept: the link may well work in a browser."""
    urls = list(dict.fromkeys(m.group(2) for m in _MD_LINK.finditer(md)))[:max_links]
    dead: set[str] = set()
    for url in urls:
        if not _public_http_url(url):
            dead.add(url)
            continue
        try:
            async with client.stream("GET", url, follow_redirects=True, timeout=12.0) as resp:
                if resp.status_code in (404, 410):
                    dead.add(url)
        except (httpx.ConnectError, httpx.InvalidURL, httpx.UnsupportedProtocol):
            dead.add(url)
        except httpx.HTTPError:
            pass  # timeouts and the like: not proof the page is gone
    if not dead:
        return md, []
    return _MD_LINK.sub(lambda m: m.group(1) if m.group(2) in dead else m.group(0), md), sorted(dead)


async def synthesize_primer(
    conn_factory: Callable[[], sqlite3.Connection],
    slug: str,
    provider: str = "auto",
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Write and save a primer now with a heavier API model (see module docstring)."""
    cfg = primer_provider_config()
    if provider and provider != "auto":
        if provider not in DEFAULT_PRIMER_MODELS or not cfg["keys"].get(provider):
            raise PrimerConfigError(f"Provider '{provider}' has no API key in .env.")
        order = [provider]
    else:
        order = cfg["order"]
    if not order:
        raise PrimerConfigError(
            "No API key for OpenAI or Gemini in .env. The daily agent run can write the primer instead."
        )

    conn = conn_factory()
    try:
        topic_name = _topic(conn, slug)["name"]
        context = primer_context(conn, slug)
    finally:
        conn.close()

    system = (
        "You write short, source-grounded primers for a researcher's personal library app. "
        "Follow the structure and rules exactly and answer with the Markdown primer only."
    )
    errors: list[str] = []
    async with httpx.AsyncClient(timeout=SYNTH_TIMEOUT_S, transport=transport) as client:
        for prov in order:
            key = cfg["keys"][prov]
            try:
                model = await resolve_model(client, prov, cfg["models"][prov], key)
            except PrimerError as e:
                errors.append(str(e))
                continue
            used_web = True
            user = f"{PRIMER_GUIDE}\n\n{context}"
            r = await _call(client, prov, model, key, system, user, web=True)
            if r.status_code == 400:  # model or account without the web search tool
                used_web = False
                r = await _call(client, prov, model, key, system, f"{PRIMER_GUIDE}\n\n{NO_WEB_NOTE}\n\n{context}", web=False)
            if r.status_code >= 400:
                errors.append(f"{prov} ({model}): {_err(r)}")
                continue
            text = _text(prov, r.json()).strip()
            if len(text) < MIN_PRIMER_CHARS:
                errors.append(f"{prov} ({model}): the answer was empty or too short.")
                continue
            text, dead = await check_links(client, text)
            conn = conn_factory()
            try:
                saved = save_primer(conn, slug, text, source="api", model=f"{prov} {model}")
            finally:
                conn.close()
            return {**saved, "web_search": used_web, "dead_links_removed": dead, "topic_name": topic_name}

    message = " | ".join(errors) or "The primer could not be written."
    conn = conn_factory()
    try:
        record_primer_error(conn, slug, message)
    finally:
        conn.close()
    raise PrimerError(message)
