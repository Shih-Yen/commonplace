/**
 * On-demand active-tab metadata & PDF candidate reader.
 * Injected only when the user opens the Commonplace extension popup.
 */
(function () {
  function metaValues(names) {
    const out = [];
    const wanted = new Set(names.map((n) => n.toLowerCase()));
    const els = document.querySelectorAll('meta[name], meta[property]');
    for (const el of els) {
      const key = (el.getAttribute('name') || el.getAttribute('property') || '').trim().toLowerCase();
      if (!wanted.has(key)) continue;
      const val = (el.getAttribute('content') || '').trim();
      if (val) out.push(val);
    }
    return out;
  }

  function firstMeta(names) {
    const vals = metaValues(names);
    return vals.length ? vals[0] : '';
  }

  function cleanDoi(raw) {
    if (!raw) return '';
    const m = String(raw).match(/\b(10\.\d{4,9}\/[^\s"'<>)\]]+)/i);
    return m ? m[1].replace(/[.,;:]+$/, '') : '';
  }

  function cleanArxiv(raw) {
    if (!raw) return '';
    const m = String(raw).match(/(?:arxiv[:\s/]+|abs\/|pdf\/)?(\d{4}\.\d{4,5})(?:v\d+)?\b/i);
    return m ? m[1] : '';
  }

  function cleanPmid(raw) {
    if (!raw) return '';
    const s = String(raw).replace(/^pmid:\s*/i, '').trim();
    if (/^\d{4,10}$/.test(s)) return s;
    const m = s.match(/pubmed\.ncbi\.nlm\.nih\.gov\/(\d{4,10})\b/i);
    return m ? m[1] : '';
  }

  function cleanPmcid(raw) {
    if (!raw) return '';
    const m = String(raw).match(/\b(PMC\d{4,10})\b/i);
    return m ? m[1].toUpperCase() : '';
  }

  function cleanBiorxiv(raw) {
    if (!raw) return '';
    const m = String(raw).match(/(10\.1101\/(?:\d{4}\.\d{2}\.\d{2}\.\d+|\d{6,}))/i);
    return m ? m[1].replace(/[.,;:]+$/, '') : '';
  }

  function parseJsonLd() {
    const out = { title: '', authors: [], date: '', venue: '', doi: '', pmid: '', pmcid: '' };
    const scripts = document.querySelectorAll('script[type="application/ld+json"]');
    for (const s of scripts) {
      let data;
      try {
        data = JSON.parse(s.textContent || 'null');
      } catch {
        continue;
      }
      const stack = Array.isArray(data) ? [...data] : [data];
      while (stack.length) {
        const node = stack.shift();
        if (!node || typeof node !== 'object') continue;
        if (Array.isArray(node['@graph'])) stack.push(...node['@graph']);
        const t = node['@type'];
        const types = Array.isArray(t) ? t : [t];
        if (!types.some((x) => typeof x === 'string' && /ScholarlyArticle|Article|MedicalScholarlyArticle/i.test(x))) {
          continue;
        }
        if (!out.title && typeof node.headline === 'string') out.title = node.headline.trim();
        if (!out.title && typeof node.name === 'string') out.title = node.name.trim();
        if (!out.date && typeof node.datePublished === 'string') out.date = node.datePublished.trim();
        if (!out.authors.length && node.author) {
          const arr = Array.isArray(node.author) ? node.author : [node.author];
          for (const a of arr) {
            if (typeof a === 'string' && a.trim()) out.authors.push(a.trim());
            else if (a && typeof a.name === 'string' && a.name.trim()) out.authors.push(a.name.trim());
          }
        }
        const idFields = [node['@id'], node.url, node.sameAs, node.identifier];
        for (const f of idFields) {
          const vals = Array.isArray(f) ? f : [f];
          for (const v of vals) {
            const txt = typeof v === 'string' ? v : (v && typeof v.value === 'string' ? v.value : '');
            if (!out.doi) out.doi = cleanDoi(txt);
            if (!out.pmid) out.pmid = cleanPmid(txt);
            if (!out.pmcid) out.pmcid = cleanPmcid(txt);
          }
        }
      }
    }
    return out;
  }

  function toAbsUrl(href) {
    try {
      const u = new URL(href, window.location.href);
      if (u.protocol === 'http:' || u.protocol === 'https:') return u.href;
    } catch {}
    return '';
  }

  const pageUrl = window.location.href || '';
  const tabIsPdf = document.contentType === 'application/pdf';
  const ld = parseJsonLd();

  const citationTitle = firstMeta(['citation_title']);
  const dcTitle = firstMeta(['dc.title']);
  const ogTitle = firstMeta(['og:title']);
  const citationAuthors = metaValues(['citation_author']);
  const dcCreators = metaValues(['dc.creator']);
  const pubDate = firstMeta(['citation_publication_date', 'citation_date', 'dc.date', 'prism.publicationDate']) || ld.date;
  const journalTitle = firstMeta(['citation_journal_title', 'citation_conference_title', 'prism.publicationName']) || ld.venue;
  const citationPdfUrl = toAbsUrl(firstMeta(['citation_pdf_url']));
  const citationAbstract = firstMeta(['citation_abstract', 'dc.description', 'description']);

  const dcIdentifiers = metaValues(['dc.identifier', 'citation_doi', 'prism.doi']);
  let doi = cleanDoi(firstMeta(['citation_doi', 'prism.doi']));
  if (!doi) {
    for (const idVal of dcIdentifiers) {
      doi = cleanDoi(idVal);
      if (doi) break;
    }
  }
  if (!doi) doi = ld.doi || cleanDoi(pageUrl);

  let arxivId = cleanArxiv(firstMeta(['citation_arxiv_id']));
  if (!arxivId && /arxiv\.org/i.test(pageUrl)) arxivId = cleanArxiv(pageUrl);

  let pmid = cleanPmid(firstMeta(['citation_pmid'])) || ld.pmid;
  if (!pmid && /pubmed\.ncbi\.nlm\.nih\.gov/i.test(pageUrl)) pmid = cleanPmid(pageUrl);

  let pmcid = ld.pmcid || cleanPmcid(pageUrl);
  let biorxivId = '';
  if (/biorxiv\.org|medrxiv\.org/i.test(pageUrl)) {
    biorxivId = cleanBiorxiv(pageUrl);
  } else if (doi && doi.startsWith('10.1101/')) {
    biorxivId = cleanBiorxiv(doi);
  }

  const pdfCandidates = [];
  const seenPdf = new Set();
  function addCandidate(raw) {
    const abs = toAbsUrl(raw);
    if (!abs || seenPdf.has(abs)) return;
    if (/\/epdf\//i.test(abs)) return;
    if (/(supplement|supporting|appendix|datasheet)/i.test(abs)) return;
    seenPdf.add(abs);
    pdfCandidates.push(abs);
  }

  if (tabIsPdf) {
    addCandidate(pageUrl);
  }
  if (citationPdfUrl) {
    addCandidate(citationPdfUrl);
  }
  const altLinks = document.querySelectorAll('link[rel~="alternate"][type="application/pdf"][href]');
  for (const el of altLinks) {
    addCandidate(el.getAttribute('href') || '');
    if (pdfCandidates.length >= 3) break;
  }

  // Fallback: same-site anchors likely pointing to the article PDF
  if (pdfCandidates.length === 0 && !tabIsPdf) {
    const curOrigin = window.location.origin;
    const anchors = Array.from(document.querySelectorAll('a[href]'));
    // Pass 1: explicit PDF button/link labels
    for (const a of anchors) {
      if (pdfCandidates.length >= 3) break;
      const abs = toAbsUrl(a.getAttribute('href') || '');
      if (!abs || !abs.startsWith(curOrigin)) continue;
      const txt = (a.textContent || a.getAttribute('aria-label') || a.getAttribute('title') || '').trim();
      if (/^(?:download\s+)?(?:full[\s-]text\s+)?pdf$/i.test(txt) || /\bdownload\s+pdf\b/i.test(txt)) {
        addCandidate(abs);
      }
    }
    // Pass 2: URL path heuristics
    for (const a of anchors) {
      if (pdfCandidates.length >= 3) break;
      const abs = toAbsUrl(a.getAttribute('href') || '');
      if (!abs || !abs.startsWith(curOrigin)) continue;
      if (/(\.pdf(\?|#|$)|\/pdf\/|\/article-pdf\/|\/pdfft\?)/i.test(abs)) {
        addCandidate(abs);
      }
    }
  }

  return {
    page: {
      url: pageUrl,
      title: document.title || ld.title || '',
      tab_is_pdf: tabIsPdf,
      meta: {
        citation_title: citationTitle || ld.title || '',
        dc_title: dcTitle,
        og_title: ogTitle,
        citation_author: citationAuthors.length ? citationAuthors : (dcCreators.length ? dcCreators : ld.authors),
        citation_publication_date: pubDate,
        citation_journal_title: journalTitle,
        citation_pdf_url: citationPdfUrl,
        citation_abstract: citationAbstract,
        citation_doi: doi,
        citation_arxiv_id: arxivId,
        citation_pmid: pmid,
      },
    },
    ids: {
      doi,
      arxiv_id: arxivId,
      pmid,
      pmcid,
      biorxiv_id: biorxivId,
    },
    pdf_candidates: pdfCandidates.slice(0, 3),
  };
})();
