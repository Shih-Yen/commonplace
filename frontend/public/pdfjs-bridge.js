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
 *   3. Optional dark-mode page invert filter for comfortable night reading.
 */
(function () {
  const params = new URLSearchParams(window.location.search);
  const rfSlug = params.get('rfSlug') || '';
  const rfPdfId = params.get('rfPdfId') || '';
  const rfFilename = params.get('rfFilename') || 'paper.pdf';

  if (!rfSlug || !rfPdfId) return;

  let saving = false;

  function postToParent(msg) {
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage(msg, window.location.origin);
      }
    } catch (_) {}
  }

  function applyNightFilter(enabled) {
    let styleEl = document.getElementById('rf-night-pdf-style');
    if (enabled) {
      if (!styleEl) {
        styleEl = document.createElement('style');
        styleEl.id = 'rf-night-pdf-style';
        styleEl.textContent =
          '#viewer .page canvas, #viewer .page .canvasWrapper { filter: invert(0.88) hue-rotate(180deg) contrast(0.95); }';
        document.head.appendChild(styleEl);
      }
    } else if (styleEl) {
      styleEl.remove();
    }
  }

  async function saveToLibrary() {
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

      const res = await fetch(`/api/papers/${encodeURIComponent(rfSlug)}/pdf`, {
        method: 'POST',
        body: fd,
      });
      if (!res.ok) {
        const txt = await res.text();
        throw new Error(txt || `HTTP ${res.status}`);
      }
      const json = await res.json();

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
      saveToLibrary();
    } else if (e.data.type === 'RF_SET_NIGHT') {
      applyNightFilter(Boolean(e.data.night));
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
    postToParent({ type: 'RF_VIEWER_READY' });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', attachDirtyWatcher);
  } else {
    attachDirtyWatcher();
  }
})();
