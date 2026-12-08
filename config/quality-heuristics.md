---
title: "Preprint & Publication Quality Heuristics (v2)"
type: config
last_updated: 2026-12-03
---

# Commonplace — Credibility & Confidence Rubric

Quantitative rubric for assigning `confidence` (`high`, `medium`, `low`) and `confidence_reason` to every research paper — with strict scrutiny on unreviewed preprints and compromised/megajournal venues.

> **How `rf-daily-feed` must use this file:** Read this before scoring candidates. Combine the deterministic `provenance` fields attached to `/tmp/rf_shortlist.json` (venue tier, OpenAlex author h-index/works, verified GitHub code status) with the flags below. Always record a crisp, auditable `confidence_reason` (<= 160 chars) explaining the exact score/flags — the GUI displays it on hover/click over the confidence pill.

---

## 1 · Three-Tier Venue Classification

| Venue Tier | Source Type Chip | Examples | Starting Score |
|---|---|---|---|
| **Tier 1 — Flagship Peer-Reviewed** | `Peer-Reviewed` (emerald) | *Nature*, *Science*, *Cell*, *NEJM*, *NEJM AI*, *The Lancet*, *Lancet Digital Health*, *JAMA*, *Nature Medicine*, *Nature Methods*, *Nature Biomedical Engineering*, *Nature Communications*, *Nature Machine Intelligence*, *Nature Biotechnology*, *Science Translational Medicine*, *npj Digital Medicine*, *Medical Image Analysis*, *IEEE TMI*, *Radiology*, *Brain*, *Annals of Neurology*, *Acta Neuropathologica*, plus top peer-reviewed proceedings (**NeurIPS**, **ICML**, **ICLR**, **CVPR**, **MICCAI**, **AAAI**, **KDD**, **ML4H**, **ACM FAccT**) | **Auto-`high`** (downgrade to `medium` if >= 2 major methodological red flags appear) |
| **Tier 2 — Solid Peer-Reviewed** | `Peer-Reviewed` (emerald) | Standard domain journals: *Bioinformatics*, *JAMIA*, *Radiology: Artificial Intelligence*, *Modern Pathology*, *Laboratory Investigation*, *Cancer Research*, *Clinical Cancer Research*, *NeuroImage*, *Medical Physics*, *Computerized Medical Imaging and Graphics*, *IEEE JBHI*, *Artificial Intelligence in Medicine* | **`+1.5`** (one green flag → `high`; red flags drop to `medium`/`low`) |
| **Preprint Server** | `Preprint` (amber) | *arXiv*, *bioRxiv*, *medRxiv* | **`0.0`** (must earn `>= 3.0` **AND** pass the Provenance Gate for `high`) |
| **Non-Standard Preprint** | `Preprint` (amber) | *Research Square*, *SSRN*, *TechRxiv*, *Authorea*, *OSF* | **`-0.5`** (additional scrutiny required) |
| **Tier 3 — Caution / Red-Flag Journals** | `Caution Venue` (rose) | *Scientific Reports* (PubMed indexing halted / quality crisis), *Cureus*, *Heliyon*, *PLOS ONE*, *Cancers*, *Diagnostics*, *Applied Sciences*, *Sensors*, *MDPI* (`10.3390`), *Frontiers* (`10.3389`), *Hindawi* (`10.1155`) | **`-1.0` (`low` by default)** — gets **zero** peer-review credit, excluded from Peer-Reviewed Top Picks; only rises to `medium` with strong provenance + validation |
| **Non-Research Item** | `News / Policy` (slate) | News articles, FDA/NIH/NSF policy updates, blog posts, model announcements | Omit `confidence` (leave empty); belongs in **Broader Landscape** |

---

## 2 · Scoring Flags (For Preprints, Tier-2, and Tier-3 Venues)

### Green Flags (`+1.0` each)
| Flag | Criterion |
|---|---|
| **Tracked researcher** | Corresponding/last author is in `config/sources.yaml` tracked researchers list *(counts as Provenance Gate)* |
| **Established PI (`h-index >= 25`)** | Verified via OpenAlex `author_provenance` on last/senior author *(counts as Provenance Gate)* |
| **Top research institution** | Well-known university, academic medical center, or established research lab (e.g., Stanford, MIT, Harvard/MGH/BWH, UCSF, Oxford, Cambridge, ETH, Memorial Sloan Kettering, Mayo, DeepMind, MSR) *(counts as Provenance Gate)* |
| **Multi-institutional (`>= 3`)** | Authors span >= 3 distinct academic/clinical institutions *(counts as Provenance Gate)* |
| **Accepted at named top venue** | Abstract/metadata states accepted at a Tier-1 journal or conference *(counts as Provenance Gate)* |
| **Revised preprint (`>= v2`)** | Updated revision on arXiv/bioRxiv/medRxiv |
| **Verified open code/weights** | GitHub/HuggingFace link **verified to contain actual code/weights** (NOT empty, README-only, or static landing page) |
| **Multi-cohort / large-scale external eval** | External multi-site validation or >1,000 patients/slides across independent cohorts |
| **Rigorous controls / falsification design** | Pre-registered protocol, sham/random-example controls, matched-erasure ablations, or honest negative-result audit with released evaluation logs |
| **Recent SOTA baselines** | Re-runs recent (< 2 yr) strong baselines on matched splits (not figure-scraped) |

### Red Flags (`-1.0` each; `-1.5` where noted)
| Flag | Penalty | Criterion |
|---|---|---|
| **Potemkin / empty code repo** | **`-1.5`** | Abstract claims "code/model released" at a URL that contains 0 actual model code (README/landing page only) |
| **Figure-scraped / un-rerun baselines** | **`-1.0`** | Competitor numbers copied from published plots/papers instead of run on the same split/seeds |
| **Sweeping universal SOTA claim** | **`-1.0`** | Unreviewed preprint claims *"SOTA on every task"* or *"tiny model destroys frontier FMs"* without peer review or verified code |
| **No affiliation / solo unknown author** | **`-1.0`** | No institutional affiliation, or solo author with thin publication record (`works < 5`, `h-index < 10`) |
| **Tiny single-site dataset** | **`-1.0`** | Single small dataset (< 200 samples), no external validation |
| **Stale baselines only** | **`-1.0`** | All baselines > 3 years old, or self-comparisons only |
| **No code and no data (unknown lab)** | **`-1.0`** | Unknown group providing no code/data or "available upon request" *(waive for recognized corporate research labs like DeepMind/MSR/Anthropic/OpenAI)* |
| **No confidence intervals / seeds** | **`-1.0`** | Point estimates only with no CIs, error bars, or multi-seed spread on noisy benchmarks |
| **Marketing / promotional abstract** | **`-1.0`** | Reads like a startup pitch or press release rather than scientific reporting |

### Amber Flags (`-0.5` each)
| Flag | Criterion |
|---|---|
| **Unverified newly founded startup** | Brand-new startup affiliation with no prior peer-reviewed publication record (also blocks Spotlight eligibility) |
| **v1 from unknown group** | First version (`v1`) with no tracked authors and senior author `h-index < 20` |
| **AI-antithesis / clickbait framing (unknown group)** | Promotional *"X, not Y: <Name> sets SOTA"* framing paired with thin author record |
| **Single-site / single-scanner eval** | Sound methodology but tested at only one institution or scanner |

---

## 3 · Score → Confidence Tier Mapping & Hard Gates

| Net Score | Confidence Tier | Hard Gate |
|---|---|---|
| **`>= 3.0`** (or Tier-1 Peer-Reviewed without major red flags) | **`high`** | **Preprint Provenance Gate:** An unreviewed preprint CANNOT receive `high` without **at least one Provenance Gate green flag** (tracked researcher, senior PI `h-index >= 25`, top institution, `>= 3` institutions, or accepted at top venue). Without one, cap at **`medium`**. |
| **`0.5` to `2.5`** | **`medium`** | Include in digest; clearly marked `Preprint` or `Peer-Reviewed`; note caveats in `limitation`. |
| **`<= 0.0`** | **`low`** | Include only if directly on a core/active topic and worth flagging skeptically; **never** Lead or Top Pick. |

---

## 4 · Two-Track Top Picks (Spotlights) Policy

Every digest separates Top Picks into **two visually distinct tracks** (while **Broader Landscape / AI News** remains its own separate 3rd section):

1. **Peer-Reviewed Picks (`track: "peer_reviewed"`, 1–2 picks):** Tier-1 or strong Tier-2 peer-reviewed studies with `high` confidence. Tier-3 Caution journals are **never** eligible.
2. **Preprints to Watch (`track: "preprint"`, 2–3 picks):** High-impact preprints from credible groups (`high` or verified `medium` confidence, **never** `low` or unverified newly founded startups with Potemkin repos).

---

## 5 · Required `confidence_reason` Format

Store a concise, scannable breakdown on every paper (`<= 160 chars`) so the UI hover/click popover shows *why* it got its rating:
- Peer-reviewed example: `Tier-1 peer-reviewed (Nature BME) · Stanford lab · >168K procedures + external hospital validation.`
- Preprint `high` example: `Preprint score +3.5 (high): Cornell/Yi Wang lab (+1), 1,379 multi-cohort scans (+1), ex-vivo histology (+1), recent baselines (+1), v1 (-0.5).`
- Preprint `low` example: `Preprint score -2.5 (low): empty GitHub repo (-1.5), figure-scraped baselines (-1), universal SOTA claim (-1), unknown startup (-0.5), multi-dataset (+1.5).`
