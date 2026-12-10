/**
 * Commonplace PDF Catcher — Cross-Browser Manifest V3 Background Service Worker.
 * Compatible with Microsoft Edge, Google Chrome, and Apple Safari (via WebExtension converter).
 */
const ext = globalThis.browser || globalThis.chrome;
const DEFAULT_API_BASE = 'http://127.0.0.1:8765';
// The Commonplace server must be loopback-only: PDF bytes fetched with the user's
// publisher session are never sent anywhere else, whatever is stored in rfApiBase.
const API_BASE_RE = /^http:\/\/(127\.0\.0\.1|localhost):\d{1,5}$/;
const LOOPBACK_URL_RE = /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(:\d+)?\//i;
const ARM_TTL_MS = 10 * 60 * 1000; // 10 minutes
const RECENT_URLS = new Map(); // url -> timestamp (prevent duplicate uploads within 30s)

function getStorage() {
  return ext.storage.session || ext.storage.local;
}

function normalizeApiBase(value) {
  const v = typeof value === 'string' ? value.trim().replace(/\/+$/, '') : '';
  return API_BASE_RE.test(v) ? v : DEFAULT_API_BASE;
}

async function getApiBase() {
  try {
    const res = await ext.storage.local.get('rfApiBase');
    return normalizeApiBase(res && res.rfApiBase);
  } catch {
    return DEFAULT_API_BASE;
  }
}

// Tab URL patterns for the configured Commonplace server (both loopback spellings).
function commonplaceTabPatterns(base) {
  const port = new URL(base).port;
  return [`http://127.0.0.1:${port}/*`, `http://localhost:${port}/*`];
}

async function getArmState() {
  try {
    const res = await getStorage().get('rfArm');
    const arm = res && res.rfArm;
    if (!arm) return null;
    if (arm.expiresAt && Date.now() > arm.expiresAt) {
      await clearArmState();
      return null;
    }
    return arm;
  } catch {
    return null;
  }
}

async function setArmState(arm) {
  await getStorage().set({ rfArm: arm });
  if (ext.action && ext.action.setBadgeText) {
    try {
      await ext.action.setBadgeBackgroundColor({ color: '#4f46e5' });
      await ext.action.setBadgeText({ text: arm ? 'REC' : '' });
    } catch {}
  }
  await notifyRfTabs({ type: 'RF_ARM_STATE', arm });
}

async function clearArmState() {
  try {
    await getStorage().remove('rfArm');
  } catch {}
  if (ext.action && ext.action.setBadgeText) {
    try {
      await ext.action.setBadgeText({ text: '' });
    } catch {}
  }
  await notifyRfTabs({ type: 'RF_ARM_STATE', arm: null });
}

async function flashSuccessBadge() {
  if (!ext.action || !ext.action.setBadgeText) return;
  try {
    await ext.action.setBadgeBackgroundColor({ color: '#059669' });
    await ext.action.setBadgeText({ text: 'OK' });
    setTimeout(async () => {
      const arm = await getArmState();
      try {
        await ext.action.setBadgeBackgroundColor({ color: '#4f46e5' });
        await ext.action.setBadgeText({ text: arm ? 'REC' : '' });
      } catch {}
    }, 4500);
  } catch {}
}

async function notifyRfTabs(payload) {
  try {
    const tabs = await ext.tabs.query({ url: commonplaceTabPatterns(await getApiBase()) });
    for (const t of tabs) {
      if (t.id) {
        ext.tabs.sendMessage(t.id, payload).catch(() => {});
      }
    }
  } catch {}
}

function isLikelyPdfUrl(url) {
  if (!url || !/^https?:\/\//i.test(url)) return false;
  if (LOOPBACK_URL_RE.test(url)) return false; // never re-capture from a local Commonplace server
  return (
    /\.pdf(\?|#|$)/i.test(url) ||
    /\/pdf\/[^/?#]+/i.test(url) ||
    /\/article-pdf\//i.test(url) ||
    /\/epdf\//i.test(url) ||
    /[?&](?:download|format|type)=pdf\b/i.test(url) ||
    /\/pdfft\?/i.test(url)
  );
}

function extractFilenameFromUrl(url, fallback = 'paper.pdf') {
  try {
    const u = new URL(url);
    const seg = u.pathname.split('/').filter(Boolean).pop() || '';
    if (seg && /\.pdf$/i.test(seg)) return decodeURIComponent(seg);
    if (seg) return `${decodeURIComponent(seg).slice(0, 48)}.pdf`;
  } catch {}
  return fallback;
}

function isPdfBytes(buf) {
  if (!buf || buf.byteLength < 8192) return false;
  const b = new Uint8Array(buf, 0, 5);
  return b[0] === 0x25 && b[1] === 0x50 && b[2] === 0x44 && b[3] === 0x46; // %PDF
}

async function fetchPdfBytesWithSession(url) {
  const res = await fetch(url, { credentials: 'include', redirect: 'follow' });
  if (!res.ok) throw new Error(`Publisher returned HTTP ${res.status}`);
  const buf = await res.arrayBuffer();
  if (!isPdfBytes(buf)) {
    throw new Error('URL did not return a valid PDF document (may require login or a direct PDF link)');
  }
  return { buf, finalUrl: res.url || url };
}

async function uploadPdfToPaper(slug, buf, filename) {
  const base = await getApiBase();
  const fd = new FormData();
  fd.append('file', new Blob([buf], { type: 'application/pdf' }), filename || `${slug}.pdf`);
  const res = await fetch(`${base}/api/papers/${encodeURIComponent(slug)}/pdf`, {
    method: 'POST',
    body: fd,
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(txt || `Commonplace HTTP ${res.status}`);
  }
  return res.json();
}

async function autoAttachPdf(buf, filename, sourceUrl) {
  const base = await getApiBase();
  const fd = new FormData();
  fd.append('file', new Blob([buf], { type: 'application/pdf' }), filename || 'paper.pdf');
  if (sourceUrl) fd.append('source_url', sourceUrl);
  const res = await fetch(`${base}/api/pdfs/auto-attach`, {
    method: 'POST',
    body: fd,
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(txt || `Commonplace HTTP ${res.status}`);
  }
  return res.json();
}

function wasRecentlyCaptured(url) {
  const prev = RECENT_URLS.get(url);
  if (prev && Date.now() - prev < 30_000) return true;
  RECENT_URLS.set(url, Date.now());
  for (const [k, ts] of RECENT_URLS.entries()) {
    if (Date.now() - ts > 60_000) RECENT_URLS.delete(k);
  }
  return false;
}

async function getAutoClosePref() {
  try {
    const res = await ext.storage.local.get('rfAutoClose');
    return res && typeof res.rfAutoClose === 'boolean' ? res.rfAutoClose : true;
  } catch {
    return true;
  }
}

async function finishArmedCapture(arm, saved, fname) {
  await flashSuccessBadge();
  await notifyRfTabs({
    type: 'RF_CAPTURE_DONE',
    slug: arm.slug,
    title: arm.title,
    label: saved.label || (saved.is_primary ? 'Main Paper' : 'Supplement'),
    is_primary: saved.is_primary,
    filename: fname,
  });

  const autoClose = await getAutoClosePref();
  if (autoClose && arm.companionWindowId) {
    const compWinId = arm.companionWindowId;
    const rfWinId = arm.rfWindowId;
    const rfTabId = arm.rfTabId;
    await clearArmState();
    setTimeout(async () => {
      try {
        if (ext.windows && ext.windows.remove) {
          await ext.windows.remove(compWinId);
        }
      } catch {}
      try {
        if (rfWinId && ext.windows && ext.windows.update) {
          await ext.windows.update(rfWinId, { focused: true });
        }
        if (rfTabId && ext.tabs && ext.tabs.update) {
          await ext.tabs.update(rfTabId, { active: true });
        }
      } catch {}
    }, 350);
  }
}

async function openCompanionWindow(sourceUrl, rfWinId) {
  if (ext.windows && ext.windows.create) {
    try {
      let left = 520;
      let top = 60;
      let width = 760;
      let height = 820;
      if (rfWinId && ext.windows.get) {
        try {
          const rfWin = await ext.windows.get(rfWinId);
          if (rfWin && typeof rfWin.width === 'number' && typeof rfWin.height === 'number') {
            width = Math.max(660, Math.min(920, Math.round(rfWin.width * 0.54)));
            height = Math.max(640, rfWin.height - 24);
            left = Math.max(0, Math.round((rfWin.left || 40) + Math.max(0, rfWin.width - width)));
            top = Math.max(0, Math.round((rfWin.top || 40) + 12));
          }
        } catch {}
      }
      const win = await ext.windows.create({
        url: sourceUrl,
        type: 'popup',
        focused: true,
        left,
        top,
        width,
        height,
      });
      if (win && win.id) {
        const tabId = win.tabs && win.tabs[0] && win.tabs[0].id ? win.tabs[0].id : null;
        return { windowId: win.id, tabId };
      }
    } catch {
      // Fall back to regular tab if browser restricts popup creation
    }
  }
  const createdTab = await ext.tabs.create({ url: sourceUrl, active: true });
  return { windowId: null, tabId: createdTab && createdTab.id ? createdTab.id : null };
}

// Clear companionWindowId if user closes the side popup manually
if (ext.windows && ext.windows.onRemoved) {
  ext.windows.onRemoved.addListener(async (closedWinId) => {
    const arm = await getArmState();
    if (arm && arm.companionWindowId === closedWinId) {
      arm.companionWindowId = null;
      await getStorage().set({ rfArm: arm });
    }
  });
}

// Track child tabs spawned from an armed publisher tab (e.g., target="_blank" Download PDF links)
if (ext.tabs && ext.tabs.onCreated) {
  ext.tabs.onCreated.addListener(async (tab) => {
    const arm = await getArmState();
    if (!arm || !tab.id) return;
    if (tab.openerTabId && (arm.armedTabIds || []).includes(tab.openerTabId)) {
      if (!arm.armedTabIds.includes(tab.id)) {
        arm.armedTabIds.push(tab.id);
        await getStorage().set({ rfArm: arm });
      }
    }
  });
}

// Auto-Capture Route 1: Inline PDF viewer tabs opened from an armed tab
if (ext.tabs && ext.tabs.onUpdated) {
  ext.tabs.onUpdated.addListener(async (tabId, changeInfo, tab) => {
    if (changeInfo.status !== 'complete') return;
    const url = tab.url || changeInfo.url || '';
    if (!isLikelyPdfUrl(url)) return;

    const arm = await getArmState();
    if (!arm || !(arm.armedTabIds || []).includes(tabId)) return;
    if (wasRecentlyCaptured(url)) return;

    try {
      const { buf, finalUrl } = await fetchPdfBytesWithSession(url);
      const fname = extractFilenameFromUrl(finalUrl, `${arm.slug}.pdf`);
      const saved = await uploadPdfToPaper(arm.slug, buf, fname);
      await finishArmedCapture(arm, saved, fname);
    } catch (err) {
      // Quietly ignore if URL turned out to be HTML landing page; user can still click toolbar button
      if (err && !String(err.message).includes('valid PDF')) {
        await notifyRfTabs({
          type: 'RF_CAPTURE_ERROR',
          slug: arm.slug,
          error: err.message || 'Inline PDF capture failed',
        });
      }
    }
  });
}

// Auto-Capture Route 2: Browser Download Interception (Edge & Chrome; safely skipped if Safari omits downloads API)
if (ext.downloads && ext.downloads.onCreated) {
  ext.downloads.onCreated.addListener(async (item) => {
    const arm = await getArmState();
    if (!arm) return;

    const url = item.finalUrl || item.url || '';
    if (!url || LOOPBACK_URL_RE.test(url)) return;
    if (/^blob:/i.test(url)) return; // blob downloads are tab-scoped; let normal download complete

    const looksPdf =
      (item.mime || '').toLowerCase().includes('pdf') ||
      /\.pdf(\?|$)/i.test(item.filename || '') ||
      isLikelyPdfUrl(url);
    if (!looksPdf) return;
    if (wasRecentlyCaptured(url)) return;

    try {
      const { buf, finalUrl } = await fetchPdfBytesWithSession(url);
      const fname =
        (item.filename && item.filename.split(/[/\\]/).pop()) ||
        extractFilenameFromUrl(finalUrl, `${arm.slug}.pdf`);
      const saved = await uploadPdfToPaper(arm.slug, buf, fname);

      // Only cancel & erase the ~/Downloads copy AFTER upload to Commonplace succeeded!
      try {
        await ext.downloads.cancel(item.id);
        await ext.downloads.erase({ id: item.id });
      } catch {}

      await finishArmedCapture(arm, saved, fname);
    } catch (err) {
      // Fail-safe: do NOT cancel download so the user still gets the file in ~/Downloads
      await notifyRfTabs({
        type: 'RF_CAPTURE_ERROR',
        slug: arm.slug,
        error: `Auto-catch fell back to normal download (${err?.message || 'fetch blocked'}).`,
      });
    }
  });
}

// Message handler for both rf-bridge.js (Commonplace page) and popup.js (toolbar button)
ext.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg !== 'object') return false;

  (async () => {
    try {
      if (msg.type === 'GET_ARM_STATE') {
        sendResponse(await getArmState());
        return;
      }

      if (msg.type === 'RF_ARM_CAPTURE') {
        const prevArm = await getArmState();
        if (prevArm && prevArm.companionWindowId && ext.windows && ext.windows.remove) {
          try {
            await ext.windows.remove(prevArm.companionWindowId);
          } catch {}
        }
        const rfWinId = sender?.tab?.windowId || null;
        const { windowId, tabId } = await openCompanionWindow(msg.sourceUrl, rfWinId);
        const arm = {
          slug: msg.slug,
          title: msg.title || msg.slug,
          sourceUrl: msg.sourceUrl,
          armedTabIds: tabId ? [tabId] : [],
          companionWindowId: windowId,
          rfWindowId: rfWinId,
          rfTabId: sender?.tab?.id || null,
          expiresAt: Date.now() + ARM_TTL_MS,
        };
        await setArmState(arm);
        sendResponse({ ok: true, arm });
        return;
      }

      if (msg.type === 'RF_DISARM_CAPTURE') {
        const prevArm = await getArmState();
        await clearArmState();
        if (prevArm && prevArm.companionWindowId && ext.windows && ext.windows.remove) {
          try {
            await ext.windows.remove(prevArm.companionWindowId);
          } catch {}
        }
        sendResponse({ ok: true });
        return;
      }

      if (msg.type === 'POPUP_ATTACH_TO_SLUG') {
        const { buf, finalUrl } = await fetchPdfBytesWithSession(msg.url);
        const fname = extractFilenameFromUrl(finalUrl, `${msg.slug}.pdf`);
        const saved = await uploadPdfToPaper(msg.slug, buf, fname);
        await flashSuccessBadge();
        await notifyRfTabs({
          type: 'RF_CAPTURE_DONE',
          slug: msg.slug,
          title: msg.title || msg.slug,
          label: saved.label || (saved.is_primary ? 'Main Paper' : 'Supplement'),
          is_primary: saved.is_primary,
          filename: fname,
        });
        sendResponse({ ok: true, saved, filename: fname });
        return;
      }

      if (msg.type === 'POPUP_AUTO_ATTACH') {
        const { buf, finalUrl } = await fetchPdfBytesWithSession(msg.url);
        const fname = extractFilenameFromUrl(finalUrl, 'paper.pdf');
        const res = await autoAttachPdf(buf, fname, finalUrl);
        if (res.matched) {
          await flashSuccessBadge();
          await notifyRfTabs({
            type: 'RF_CAPTURE_DONE',
            slug: res.slug,
            title: res.title,
            label: res.label || (res.is_primary ? 'Main Paper' : 'Supplement'),
            is_primary: res.is_primary,
            filename: fname,
          });
        }
        sendResponse(res);
        return;
      }

      if (msg.type === 'POPUP_SAVE_INBOX') {
        const base = await getApiBase();
        const r = await fetch(`${base}/api/inbox`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            url: msg.url,
            title: msg.title || '',
            notes: msg.notes || '',
            source: 'browser-extension',
          }),
        });
        if (!r.ok) throw new Error(`Commonplace HTTP ${r.status}`);
        await flashSuccessBadge();
        sendResponse({ ok: true });
        return;
      }

      sendResponse({ ok: false, error: 'Unknown message type' });
    } catch (err) {
      sendResponse({ ok: false, error: err?.message || String(err) });
    }
  })();

  return true; // keep async message channel open
});
