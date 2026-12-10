/**
 * Commonplace — In-Place Save Bridge for Mozilla's Pre-Built PDF.js Viewer.
 *
 * Runs inside `/pdfjs/web/viewer.html` (same-origin on http://127.0.0.1:8765).
 * Enables:
 *   1. Cmd+S / Ctrl+S and parent "Save to Library" button -> serializes all PDF.js
 *      highlights, FreeText notes, and ink annotations via `pdfDocument.saveDocument()`
 *      and POSTs them straight back to `/api/papers/<slug>/pdf` (in-place overwrite +
 *      automatic PyMuPDF annotation indexing into SQLite FTS5).
 *   2. Live dirty-state notification to the parent modal when unsaved annotations exist.
 *   3. Night / sepia page appearance that follows the app theme (rules in /pdfjs-bridge.css).
 *
 * The reader (ReaderShell) always opens the viewer with `rfV2=1`, which enables
 * (docs/plans/paperdesk-overhaul.md §3.1):
 *   - save-conflict detection: the hash of the bytes PDF.js opened is sent as
 *     `expected_sha256`; HTTP 409 -> RF_SAVE_RESULT {conflict: true}
 *   - RF_PAGE_CHANGED / RF_SELECTION / RF_OUTLINE out, RF_GOTO / RF_SET_APPEARANCE in
 *   - PDF.js's floating "Highlight" button for text selections
 * Without `rfV2=1` only in-place save and dirty-state notifications run (the Classic
 * reader that opened the viewer that way was retired on 2026-12-10).
 */
(function () {
  const params = new URLSearchParams(window.location.search);
  const rfSlug = params.get('rfSlug') || '';
  const rfPdfId = params.get('rfPdfId') || '';
  const rfFilename = params.get('rfFilename') || 'paper.pdf';

  if (!rfSlug || !rfPdfId) return;

  const isV2 = params.get('rfV2') === '1';
  let saving = false;
  // v2: SHA-256 (hex) of the file as last loaded/saved; '' when unknown (no conflict check).
  let baseShaPromise = Promise.resolve('');

  function postToParent(msg) {
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage(msg, window.location.origin);
      }
    } catch (_) {}
  }

  // viewer.html's CSP (style-src 'self') blocks inline <style>, so the night/sepia rules live
  // in the same-origin /pdfjs-bridge.css and are switched by classes on <html>.
  (function loadAppearanceCss() {
    if (document.getElementById('rf-bridge-css')) return;
    const link = document.createElement('link');
    link.id = 'rf-bridge-css';
    link.rel = 'stylesheet';
    link.href = '/pdfjs-bridge.css';
    (document.head || document.documentElement).appendChild(link);
  })();

  function applyNightFilter(enabled) {
    document.documentElement.classList.toggle('rf-night', Boolean(enabled));
  }

  async function saveToLibrary(opts) {
    const force = Boolean(opts && opts.force);
    if (saving) return;
    const app = window.PDFViewerApplication;
    if (!app || !app.pdfDocument) {
      postToParent({ type: 'RF_SAVE_RESULT', ok: false, error: 'PDF not loaded yet' });
      return;
    }

    saving = true;
    postToParent({ type: 'RF_SAVE_START' });

    try {
      // Commit any active text/freetext editor before serializing
      if (document.activeElement && typeof document.activeElement.blur === 'function') {
        document.activeElement.blur();
      }
      await new Promise((r) => setTimeout(r, 40));

      const data = await app.pdfDocument.saveDocument();
      const blob = new Blob([data], { type: 'application/pdf' });
      const fd = new FormData();
      fd.append('file', blob, rfFilename);
      fd.append('replace_pdf_id', rfPdfId);
      fd.append('skip_figures', '1');
      if (isV2 && !force) {
        const expected = await baseShaPromise;
        if (expected) fd.append('expected_sha256', expected);
      }

      const res = await fetch(`/api/papers/${encodeURIComponent(rfSlug)}/pdf`, {
        method: 'POST',
        body: fd,
      });
      if (res.status === 409 && isV2) {
        let info = {};
        try {
          info = await res.json();
        } catch (_) {}
        postToParent({
          type: 'RF_SAVE_RESULT',
          ok: false,
          conflict: true,
          current_sha256: info.current_sha256 || '',
          error: info.detail || 'This PDF changed on disk after it was opened.',
        });
        return;
      }
      if (!res.ok) {
        const txt = await res.text();
        throw new Error(txt || `HTTP ${res.status}`);
      }
      const json = await res.json();
      if (isV2 && json.content_sha256) baseShaPromise = Promise.resolve(json.content_sha256);

      // Clear PDF.js unsaved-changes dirty flag so closing doesn't prompt browser leave dialog
      try {
        if (app.pdfDocument.annotationStorage && typeof app.pdfDocument.annotationStorage.resetModified === 'function') {
          app.pdfDocument.annotationStorage.resetModified();
        }
      } catch (_) {}

      postToParent({
        type: 'RF_SAVE_RESULT',
        ok: true,
        annotations_count: json.annotations_count ?? 0,
        content_sha256: json.content_sha256 || '',
      });
      postToParent({ type: 'RF_DIRTY_STATE', dirty: false });
    } catch (err) {
      postToParent({
        type: 'RF_SAVE_RESULT',
        ok: false,
        error: err && err.message ? err.message : String(err),
      });
    } finally {
      saving = false;
    }
  }

  // Intercept Cmd+S / Ctrl+S inside the PDF viewer to save directly to Commonplace
  window.addEventListener(
    'keydown',
    function (e) {
      if ((e.metaKey || e.ctrlKey) && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        e.stopPropagation();
        saveToLibrary();
      }
    },
    true,
  );

  // Listen for commands from parent React PdfReaderModal
  window.addEventListener('message', function (e) {
    if (e.origin !== window.location.origin || !e.data) return;
    if (e.data.type === 'RF_SAVE_PDF') {
      saveToLibrary({ force: e.data.force === true });
    } else if (isV2 && e.data.type === 'RF_SET_APPEARANCE') {
      applyAppearance(e.data.mode);
    } else if (isV2 && e.data.type === 'RF_GOTO') {
      gotoLocation(e.data);
    } else if (isV2 && e.data.type === 'RF_SET_CATALOG') {
      catalogLabels = Array.isArray(e.data.figureLabels) ? e.data.figureLabels.map(String) : [];
    }
  });

  // Watch annotationStorage dirty state once PDF.js initializes
  function attachDirtyWatcher() {
    const app = window.PDFViewerApplication;
    if (!app || !app.pdfDocument || !app.pdfDocument.annotationStorage) {
      setTimeout(attachDirtyWatcher, 400);
      return;
    }
    const storage = app.pdfDocument.annotationStorage;
    const prevOnSetModified = storage.onSetModified;
    storage.onSetModified = function () {
      if (typeof prevOnSetModified === 'function') prevOnSetModified.call(this);
      postToParent({ type: 'RF_DIRTY_STATE', dirty: true });
    };
    const prevOnResetModified = storage.onResetModified;
    storage.onResetModified = function () {
      if (typeof prevOnResetModified === 'function') prevOnResetModified.call(this);
      postToParent({ type: 'RF_DIRTY_STATE', dirty: false });
    };
    if (isV2) {
      startV2(app);
      postToParent({
        type: 'RF_VIEWER_READY',
        numPages: app.pdfDocument.numPages,
        fingerprint: (app.pdfDocument.fingerprints && app.pdfDocument.fingerprints[0]) || '',
      });
    } else {
      postToParent({ type: 'RF_VIEWER_READY' });
    }
  }

  // ---------------------------------------------------------------- Reader v2 only

  // PDF.js fires `webviewerloaded` on the (same-origin) parent document before it reads
  // its options; that is the supported moment to change AppOptions.
  if (isV2) {
    const onViewerLoaded = function (e) {
      if (!e.detail || e.detail.source !== window) return;
      cleanupViewerLoaded();
      try {
        const opts = window.PDFViewerApplicationOptions;
        opts.set('enableHighlightFloatingButton', true);
        // Reader v2 has its own Outline panel: open with PDF.js's sidebar closed (still toggleable).
        opts.set('sidebarViewOnLoad', 0);
      } catch (_) {}
    };
    let parentDoc = null;
    try {
      parentDoc = window.parent && window.parent !== window ? window.parent.document : null;
    } catch (_) {}
    const cleanupViewerLoaded = function () {
      if (parentDoc) parentDoc.removeEventListener('webviewerloaded', onViewerLoaded);
      document.removeEventListener('webviewerloaded', onViewerLoaded);
    };
    if (parentDoc) parentDoc.addEventListener('webviewerloaded', onViewerLoaded);
    document.addEventListener('webviewerloaded', onViewerLoaded);
    window.addEventListener('pagehide', cleanupViewerLoaded);
  }

  function applyAppearance(mode) {
    applyNightFilter(mode === 'night');
    document.documentElement.classList.toggle('rf-sepia', mode === 'sepia');
    // PDF.js toolbar/sidebar colors use light-dark(); pin the scheme to the app theme.
    try {
      document.documentElement.style.setProperty('color-scheme', mode === 'night' ? 'dark' : 'light');
    } catch (_) {}
  }

  // Reader v2 follows the app theme (light / sepia / dark) on the same-origin parent.
  function appearanceFromParentTheme() {
    try {
      const cl = window.parent.document.documentElement.classList;
      if (cl.contains('dark')) return 'night';
      if (cl.contains('theme-sepia')) return 'sepia';
      return 'normal';
    } catch (_) {
      return null;
    }
  }

  if (isV2 && window.parent && window.parent !== window) {
    const initial = appearanceFromParentTheme();
    if (initial) applyAppearance(initial);
    try {
      new MutationObserver(function () {
        const next = appearanceFromParentTheme();
        if (next) applyAppearance(next);
      }).observe(window.parent.document.documentElement, { attributes: true, attributeFilter: ['class'] });
    } catch (_) {}
  }

  // Position reports are only persisted after the reader actually moved: before that, the
  // viewer may sit on p. 1 while the parent is still asking "Resume at p. N?".
  let userMoved = false;
  function markUserMoved() {
    userMoved = true;
  }

  function whenInitialViewSet(app) {
    return new Promise(function (resolve) {
      const started = Date.now();
      (function check() {
        if (app.isInitialViewSet && app.pdfViewer && app.pdfViewer.pagesCount > 0) {
          // let setInitialView's own scroll settle first
          requestAnimationFrame(function () {
            requestAnimationFrame(resolve);
          });
        } else if (Date.now() - started < 15000) {
          setTimeout(check, 50);
        }
      })();
    });
  }

  async function gotoLocation(msg) {
    const app = window.PDFViewerApplication;
    if (!app || !app.pdfViewer) return;
    await whenInitialViewSet(app);
    if (!msg.user && userMoved) return; // don't yank the reader after they started scrolling
    const page = Math.max(1, Math.min(Number(msg.page) || 1, app.pdfViewer.pagesCount || 1));
    if (msg.user) markUserMoved();
    const top = typeof msg.top === 'number' && isFinite(msg.top) ? msg.top : null;
    if (top === null) {
      app.pdfViewer.scrollPageIntoView({ pageNumber: page });
    } else {
      app.pdfViewer.scrollPageIntoView({ pageNumber: page, destArray: [null, { name: 'XYZ' }, null, top, null] });
    }
  }

  async function computeSha(app) {
    try {
      if (!window.crypto || !window.crypto.subtle) return '';
      const data = await app.pdfDocument.getData();
      const digest = await window.crypto.subtle.digest('SHA-256', data);
      return Array.from(new Uint8Array(digest))
        .map(function (b) {
          return b.toString(16).padStart(2, '0');
        })
        .join('');
    } catch (_) {
      return '';
    }
  }

  async function sendOutline(app) {
    const doc = app.pdfDocument;
    const items = [];
    try {
      const outline = await doc.getOutline();
      const walk = async function (nodes, depth) {
        for (const node of nodes || []) {
          if (items.length >= 1000) return;
          let page = 0;
          let top = null;
          try {
            let dest = node.dest;
            if (typeof dest === 'string') dest = await doc.getDestination(dest);
            if (Array.isArray(dest) && dest.length) {
              const ref = dest[0];
              if (ref && typeof ref === 'object') page = (await doc.getPageIndex(ref)) + 1;
              else if (Number.isInteger(ref)) page = ref + 1;
              const kind = dest[1] && dest[1].name;
              if (kind === 'XYZ' && typeof dest[3] === 'number') top = dest[3];
              else if ((kind === 'FitH' || kind === 'FitBH') && typeof dest[2] === 'number') top = dest[2];
            }
          } catch (_) {}
          if (page > 0) items.push({ title: String(node.title || '').trim() || '(untitled)', page: page, depth: depth, top: top });
          if (node.items && node.items.length) await walk(node.items, depth + 1);
        }
      };
      await walk(outline, 0);
    } catch (_) {}
    postToParent({ type: 'RF_OUTLINE', items: items });
  }

  function watchPosition(app) {
    let last = null;
    let timer = null;
    const flush = function () {
      timer = null;
      if (!last) return;
      postToParent({
        type: 'RF_PAGE_CHANGED',
        page: last.pageNumber,
        scale: last.scale,
        top: typeof last.top === 'number' ? Math.round(last.top) : null,
        user: userMoved,
      });
    };
    app.eventBus.on('updateviewarea', function (evt) {
      last = evt && evt.location;
      if (timer === null) timer = setTimeout(flush, 400);
    });
    ['wheel', 'keydown', 'pointerdown', 'touchstart'].forEach(function (t) {
      window.addEventListener(t, markUserMoved, { capture: true, passive: true });
    });
  }

  function watchSelection() {
    let shown = false;
    let pointerDown = false;
    let timer = null;

    const report = function () {
      timer = null;
      const sel = window.getSelection();
      let payload = null;
      if (sel && !sel.isCollapsed && sel.rangeCount > 0) {
        const range = sel.getRangeAt(0);
        const startEl =
          range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentElement;
        const pageEl = startEl && startEl.closest ? startEl.closest('#viewer .page') : null;
        const text = sel.toString().replace(/\s+/g, ' ').trim();
        if (pageEl && text) {
          const r = range.getBoundingClientRect();
          payload = {
            text: text.slice(0, 4000),
            page: Number(pageEl.getAttribute('data-page-number')) || 1,
            rect: { x: r.left, y: r.top, width: r.width, height: r.height },
          };
        }
      }
      if (payload || shown) postToParent({ type: 'RF_SELECTION', selection: payload });
      shown = Boolean(payload);
    };
    const schedule = function (ms) {
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(report, ms);
    };

    document.addEventListener('selectionchange', function () {
      if (!pointerDown) schedule(250);
    });
    window.addEventListener('pointerdown', function () {
      pointerDown = true;
    }, true);
    window.addEventListener('pointerup', function () {
      pointerDown = false;
      schedule(30);
    }, true);
    // Positions go stale while scrolling: hide, then re-measure once scrolling stops.
    const container = document.getElementById('viewerContainer');
    if (container) {
      container.addEventListener('scroll', function () {
        if (shown) {
          shown = false;
          postToParent({ type: 'RF_SELECTION', selection: null });
        }
        schedule(200);
      }, { passive: true });
    }
  }

  function normalizeMentionLabel(prefix, num) {
    const p = String(prefix || '').toLowerCase().replace(/\s+/g, ' ').trim();
    const n = String(num || '').replace(/^s/i, 'S');
    if (p.startsWith('table')) return `Table ${n}`;
    if (p.startsWith('supp')) return `Supplementary Fig. ${n}`;
    if (p.startsWith('ext')) return `Extended Data Fig. ${n}`;
    return `Figure ${n}`;
  }

  let catalogLabels = [];

  function caretAtPoint(x, y) {
    if (document.caretPositionFromPoint) {
      const pos = document.caretPositionFromPoint(x, y);
      if (pos && pos.offsetNode) return { node: pos.offsetNode, offset: pos.offset };
    }
    if (document.caretRangeFromPoint) {
      const range = document.caretRangeFromPoint(x, y);
      if (range && range.startContainer) return { node: range.startContainer, offset: range.startOffset };
    }
    return null;
  }

  function matchKnownFigureAtClick(e) {
    if (!catalogLabels.length) return '';
    const caret = caretAtPoint(e.clientX, e.clientY);
    if (!caret || caret.node.nodeType !== 3) return '';
    const str = caret.node.nodeValue || '';
    const offset = caret.offset;
    const winStart = Math.max(0, offset - 36);
    const winEnd = Math.min(str.length, offset + 36);
    const slice = str.slice(winStart, winEnd);
    const localOff = offset - winStart;
    const re = /(Supplementary\s+Fig(?:ure)?\.?|Extended\s+Data\s+Fig(?:ure)?\.?|Fig(?:ure)?\.?|Table)\s*(S?\d+[a-z]?)/gi;
    const lowerSet = new Set(catalogLabels.map((l) => l.toLowerCase()));
    let m;
    while ((m = re.exec(slice)) !== null) {
      if (localOff >= m.index - 1 && localOff <= m.index + m[0].length + 1) {
        const norm = normalizeMentionLabel(m[1], m[2]);
        const base = norm.replace(/[a-z]$/, '');
        if (lowerSet.has(norm.toLowerCase())) return norm;
        if (lowerSet.has(base.toLowerCase())) return base;
      }
    }
    return '';
  }

  function watchLinks(app) {
    const viewer = document.getElementById('viewer') || document;
    viewer.addEventListener(
      'click',
      async function (e) {
        if (e.button !== 0 || e.altKey) return;
        const sel = window.getSelection();
        if (sel && !sel.isCollapsed && sel.toString().trim().length > 0) return;

        const target = e.target;
        const link = target && target.closest ? target.closest('.annotationLayer a') : null;
        if (link) {
          const href = link.getAttribute('href') || '';
          if (!link.classList.contains('internalLink') && /^(?:https?:|mailto:|tel:)/i.test(href)) return;
          e.preventDefault();
          e.stopPropagation();
          let page = 0;
          let x = null;
          let y = null;
          try {
            const doc = app.pdfDocument;
            if (href.startsWith('#')) {
              const raw = decodeURIComponent(href.slice(1));
              const pm = raw.match(/^(?:page=)(\d+)/i);
              if (pm) {
                page = Number(pm[1]) || 0;
              } else if (doc) {
                let dest = null;
                if (raw.startsWith('[')) {
                  try { dest = JSON.parse(raw); } catch (_) {}
                }
                if (!dest) dest = await doc.getDestination(raw);
                if (Array.isArray(dest) && dest.length) {
                  const ref = dest[0];
                  if (ref && typeof ref === 'object') page = (await doc.getPageIndex(ref)) + 1;
                  else if (Number.isInteger(ref)) page = ref + 1;
                  const kind = dest[1] && dest[1].name;
                  if (kind === 'XYZ') {
                    if (typeof dest[2] === 'number') x = Math.round(dest[2] * 10) / 10;
                    if (typeof dest[3] === 'number') y = Math.round(dest[3] * 10) / 10;
                  } else if ((kind === 'FitH' || kind === 'FitBH') && typeof dest[2] === 'number') {
                    y = Math.round(dest[2] * 10) / 10;
                  } else if (kind === 'FitR') {
                    if (typeof dest[2] === 'number') x = Math.round(dest[2] * 10) / 10;
                    if (typeof dest[5] === 'number') y = Math.round(dest[5] * 10) / 10;
                  }
                }
              }
            }
          } catch (_) {}
          postToParent({
            type: 'RF_LINK_CLICK',
            kind: 'internal_link',
            page: page,
            x: x,
            y: y,
            text: (link.textContent || '').replace(/\s+/g, ' ').trim(),
            altKey: false,
          });
          return;
        }

        const inText = target && target.closest ? target.closest('.textLayer') : null;
        if (inText) {
          const hit = matchKnownFigureAtClick(e);
          if (hit) {
            postToParent({
              type: 'RF_LINK_CLICK',
              kind: 'text_mention',
              page: Number(inText.closest('#viewer .page')?.getAttribute('data-page-number')) || 0,
              text: hit,
              altKey: false,
            });
          }
        }
      },
      true,
    );
  }

  function startV2(app) {
    baseShaPromise = computeSha(app);
    watchPosition(app);
    watchSelection();
    watchLinks(app);
    sendOutline(app);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', attachDirtyWatcher);
  } else {
    attachDirtyWatcher();
  }
})();
