const ext = globalThis.browser || globalThis.chrome;
const DEFAULT_API_BASE = 'http://127.0.0.1:8765';
// Loopback-only, same rule as background.js: PDFs and requests never leave this machine.
const API_BASE_RE = /^http:\/\/(127\.0\.0\.1|localhost):\d{1,5}$/;
let API_BASE = DEFAULT_API_BASE;

function cleanApiBase(value) {
  return typeof value === 'string' ? value.trim().replace(/\/+$/, '') : '';
}

const srvDot = document.getElementById('srvDot');
const srvText = document.getElementById('srvText');
const importBox = document.getElementById('importBox');
const importBadge = document.getElementById('importBadge');
const importLoading = document.getElementById('importLoading');
const importBody = document.getElementById('importBody');
const importTitleInput = document.getElementById('importTitleInput');
const importMetaLine = document.getElementById('importMetaLine');
const importWarnBox = document.getElementById('importWarnBox');
const importTopicSelect = document.getElementById('importTopicSelect');
const importQueueChk = document.getElementById('importQueueChk');
const importStarChk = document.getElementById('importStarChk');
const importAttachChk = document.getElementById('importAttachChk');
const importAttachLbl = document.getElementById('importAttachLbl');
const importBtn = document.getElementById('importBtn');
const importAltBtn = document.getElementById('importAltBtn');
const openCommonplaceBtn = document.getElementById('openCommonplaceBtn');

const armBox = document.getElementById('armBox');
const armTitle = document.getElementById('armTitle');
const disarmBtn = document.getElementById('disarmBtn');
const attachArmedBtn = document.getElementById('attachArmedBtn');
const tabTitleEl = document.getElementById('tabTitle');
const autoAttachBtn = document.getElementById('autoAttachBtn');
const saveInboxBtn = document.getElementById('saveInboxBtn');
const statusBox = document.getElementById('statusBox');
const candBox = document.getElementById('candBox');
const candList = document.getElementById('candList');
const autoCloseChk = document.getElementById('autoCloseChk');
const srvInput = document.getElementById('srvInput');
const srvSaveBtn = document.getElementById('srvSaveBtn');
const srvBaseLabel = document.getElementById('srvBaseLabel');

let activeTab = null;
let currentArm = null;
let serverOnline = false;
let currentResolved = null;
let currentRequestId = null;
let lastImportedSlug = null;

function makeRequestId() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === 'function') {
    return globalThis.crypto.randomUUID();
  }
  return `req-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function showStatus(msg, isError = false) {
  statusBox.style.display = 'block';
  statusBox.className = `status ${isError ? 'err' : 'ok'}`;
  statusBox.textContent = msg;
}

function hideCandidates() {
  candBox.style.display = 'none';
  candList.innerHTML = '';
}

async function loadApiBase() {
  try {
    const res = await ext.storage.local.get('rfApiBase');
    const v = cleanApiBase(res && res.rfApiBase);
    API_BASE = API_BASE_RE.test(v) ? v : DEFAULT_API_BASE;
  } catch {
    API_BASE = DEFAULT_API_BASE;
  }
  srvInput.value = API_BASE;
  srvBaseLabel.textContent = API_BASE.replace(/^http:\/\//, '');
}

async function checkServer() {
  srvDot.className = 'dot';
  srvText.textContent = 'Checking...';
  try {
    const r = await fetch(`${API_BASE}/api/stats`);
    if (r.ok) {
      const s = await r.json();
      srvDot.className = 'dot ok';
      srvText.textContent = `${s.papers_total.toLocaleString()} papers`;
      serverOnline = true;
      return true;
    }
    throw new Error('offline');
  } catch {
    srvDot.className = 'dot err';
    srvText.textContent = 'Server offline';
    serverOnline = false;
    return false;
  }
}

async function loadTopics(preselectSlug) {
  importTopicSelect.innerHTML = '<option value="">No topic (assign later)</option>';
  try {
    const r = await fetch(`${API_BASE}/api/topics`);
    if (!r.ok) return;
    const topics = await r.json();
    for (const t of topics) {
      if (!t.is_active) continue;
      const opt = document.createElement('option');
      opt.value = t.slug;
      opt.textContent = t.name;
      importTopicSelect.appendChild(opt);
    }
    if (preselectSlug) {
      importTopicSelect.value = preselectSlug;
    }
  } catch {}
}

function showOpenInCommonplace(slug) {
  if (!slug) {
    openCommonplaceBtn.style.display = 'none';
    lastImportedSlug = null;
    return;
  }
  lastImportedSlug = slug;
  openCommonplaceBtn.style.display = 'block';
}

function renderResolved(resolved) {
  currentResolved = resolved;
  currentRequestId = makeRequestId();
  importLoading.style.display = 'none';
  importBody.style.display = 'block';
  importWarnBox.style.display = 'none';
  importAltBtn.style.display = 'none';

  const status = resolved?.status || 'unresolved';
  const meta = resolved?.metadata || {};
  const pdfCands = resolved?.pdf_candidates || [];
  const topSuggested = (resolved?.suggested_topics || [])[0]?.slug || '';

  loadTopics(topSuggested);

  const bits = [];
  if (meta.senior_author || meta.authors) {
    bits.push(meta.senior_author || String(meta.authors).split(',')[0]);
  }
  if (meta.venue) bits.push(meta.venue);
  if (meta.pub_date) bits.push(String(meta.pub_date).slice(0, 4));
  if (resolved?.confidence?.level) bits.push(`conf: ${resolved.confidence.level}`);
  importMetaLine.textContent = bits.join(' · ') || 'No bibliographic details detected';

  importTitleInput.value = meta.title || activeTab?.title || '';

  const hasPdfCand = pdfCands.length > 0;
  importAttachChk.checked = hasPdfCand;
  importAttachChk.disabled = !hasPdfCand;
  importAttachLbl.textContent = hasPdfCand ? `Attach PDF (${pdfCands.length} found)` : 'No direct PDF link';

  if (status === 'exists' && resolved.match) {
    importBadge.className = 'pill exists';
    importBadge.textContent = 'Already in library';
    importTitleInput.value = resolved.match.title || importTitleInput.value;
    importTitleInput.disabled = true;
    importTopicSelect.style.display = 'none';
    importQueueChk.closest('label').style.display = 'none';
    importStarChk.closest('label').style.display = 'none';
    if (hasPdfCand) {
      importBtn.style.display = 'block';
      importBtn.disabled = false;
      importBtn.textContent = resolved.match.has_pdf ? 'Attach Another PDF (Supplement)' : 'Attach PDF to Existing Paper';
    } else {
      importBtn.style.display = 'none';
    }
    showOpenInCommonplace(resolved.match.slug);
    return;
  }

  importTitleInput.disabled = false;
  importTopicSelect.style.display = 'block';
  importQueueChk.closest('label').style.display = 'flex';
  importStarChk.closest('label').style.display = 'flex';
  showOpenInCommonplace(null);

  if (status === 'possible_duplicate' && (resolved.near_duplicates || []).length > 0) {
    const dup = resolved.near_duplicates[0];
    importBadge.className = 'pill dup';
    importBadge.textContent = 'Possible duplicate';
    importWarnBox.style.display = 'block';
    importWarnBox.textContent = `Near-match in library: "${dup.title}" (${Math.round((dup.similarity || 0) * 100)}% ${dup.reason || 'match'})`;
    importBtn.style.display = 'block';
    importBtn.disabled = false;
    importBtn.textContent = 'Import as New Paper Anyway';
    if (hasPdfCand) {
      importAltBtn.style.display = 'block';
      importAltBtn.disabled = false;
      importAltBtn.textContent = 'Attach PDF to Existing Match';
    }
    return;
  }

  if (status === 'new') {
    importBadge.className = 'pill new';
    importBadge.textContent = 'New paper';
    importBtn.style.display = 'block';
    importBtn.disabled = false;
    importBtn.textContent = 'Import to Library';
    return;
  }

  // unresolved / blob PDF
  importBadge.className = 'pill unres';
  importBadge.textContent = 'Unresolved';
  importWarnBox.style.display = 'block';
  importWarnBox.textContent =
    resolved?.reason ||
    resolved?.fetch_error ||
    'No DOI/arXiv/PMID or article title detected — use Save Page URL to Quick Inbox or Auto-Match below.';
  importBtn.style.display = 'none';
}

async function resolveCurrentTab() {
  if (!serverOnline || !activeTab?.url) return;
  if (!/^https?:/i.test(activeTab.url)) return;
  if (/^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?\//i.test(activeTab.url)) return;

  importBox.style.display = 'block';
  importLoading.style.display = 'block';
  importBody.style.display = 'none';

  const res = await ext.runtime
    .sendMessage({
      type: 'POPUP_RESOLVE_PAGE',
      tabId: activeTab.id,
      url: activeTab.url,
      title: activeTab.title || '',
    })
    .catch((err) => ({ ok: false, error: err?.message || 'Resolve failed' }));

  if (!res || !res.ok || !res.resolved) {
    renderResolved({
      status: 'unresolved',
      reason: res?.error || 'Could not inspect this tab.',
    });
    return;
  }
  renderResolved(res.resolved);
}

async function init() {
  await loadApiBase();
  await checkServer();

  const tabs = await ext.tabs.query({ active: true, currentWindow: true });
  activeTab = tabs[0] || null;
  tabTitleEl.textContent = activeTab ? activeTab.title || activeTab.url || 'Untitled tab' : 'No active tab';

  currentArm = await ext.runtime.sendMessage({ type: 'GET_ARM_STATE' }).catch(() => null);
  if (currentArm) {
    armBox.style.display = 'block';
    armTitle.textContent = currentArm.title || currentArm.slug;
  }

  try {
    const pref = await ext.storage.local.get('rfAutoClose');
    autoCloseChk.checked = pref && typeof pref.rfAutoClose === 'boolean' ? pref.rfAutoClose : true;
  } catch {
    autoCloseChk.checked = true;
  }

  await resolveCurrentTab();
}

async function runDirectImport({ useExistingMatchSlug = null, useExistingMatchTitle = null } = {}) {
  if (!currentResolved || !activeTab?.url) return;
  const meta = { ...(currentResolved.metadata || {}), title: importTitleInput.value.trim() };
  const targetExistingSlug =
    useExistingMatchSlug || (currentResolved.status === 'exists' ? currentResolved.match?.slug : null);
  const targetExistingTitle =
    useExistingMatchTitle || (currentResolved.status === 'exists' ? currentResolved.match?.title : null);

  importBtn.disabled = true;
  importAltBtn.disabled = true;
  showStatus(targetExistingSlug ? 'Attaching PDF to existing paper...' : 'Importing paper to Commonplace...');

  const res = await ext.runtime
    .sendMessage({
      type: 'POPUP_IMPORT_PAPER',
      request_id: currentRequestId,
      metadata: meta,
      topic_slugs: importTopicSelect.value ? [importTopicSelect.value] : [],
      queue_deep_read: importQueueChk.checked,
      star: importStarChk.checked,
      source_url: activeTab.url,
      attach_pdf: importAttachChk.checked && !importAttachChk.disabled,
      existing_slug: targetExistingSlug || '',
      existing_title: targetExistingTitle || '',
      pdf_candidates: currentResolved.pdf_candidates || [],
      tab_id: activeTab.id,
      tab_url: activeTab.url,
    })
    .catch((err) => ({ ok: false, error: err?.message || 'Import failed' }));

  importBtn.disabled = false;
  importAltBtn.disabled = false;

  if (!res || !res.ok || !res.imported) {
    showStatus(res?.error || 'Import failed (retrying reuses the same request ID safely).', true);
    return;
  }

  const imp = res.imported;
  showOpenInCommonplace(imp.slug);
  checkServer();

  const verb = imp.status === 'created' ? 'Imported' : imp.status === 'replayed' ? 'Already imported' : 'Matched existing';
  if (res.pdf_attached) {
    showStatus(`${verb} "${imp.title}" and attached PDF (${res.pdf_label}).`);
  } else if (res.pdf_error) {
    showStatus(`${verb} "${imp.title}" (metadata saved; PDF blocked: ${res.pdf_error})`);
  } else {
    showStatus(`${verb} "${imp.title}" into Commonplace.`);
  }
}

importBtn.addEventListener('click', () => runDirectImport());

importAltBtn.addEventListener('click', () => {
  const dup = (currentResolved?.near_duplicates || [])[0];
  if (!dup?.slug) return;
  runDirectImport({ useExistingMatchSlug: dup.slug, useExistingMatchTitle: dup.title });
});

openCommonplaceBtn.addEventListener('click', async () => {
  if (!lastImportedSlug) return;
  const targetUrl = `${API_BASE}/?paper=${encodeURIComponent(lastImportedSlug)}`;
  try {
    await ext.tabs.create({ url: targetUrl, active: true });
  } catch {}
});

srvSaveBtn.addEventListener('click', async () => {
  const v = cleanApiBase(srvInput.value) || DEFAULT_API_BASE;
  if (!API_BASE_RE.test(v)) {
    showStatus('Server must be http://127.0.0.1:<port> or http://localhost:<port>.', true);
    return;
  }
  try {
    await ext.storage.local.set({ rfApiBase: v });
  } catch {}
  await loadApiBase();
  await checkServer();
  await resolveCurrentTab();
  showStatus(`Using Commonplace server ${API_BASE}.`);
});

autoCloseChk.addEventListener('change', async () => {
  try {
    await ext.storage.local.set({ rfAutoClose: autoCloseChk.checked });
  } catch {}
});

disarmBtn.addEventListener('click', async () => {
  await ext.runtime.sendMessage({ type: 'RF_DISARM_CAPTURE' });
  currentArm = null;
  armBox.style.display = 'none';
  showStatus('Capture disarmed.');
});

attachArmedBtn.addEventListener('click', async () => {
  if (!activeTab?.url || !currentArm) return;
  attachArmedBtn.disabled = true;
  hideCandidates();
  showStatus('Fetching PDF with browser session and uploading...');
  const res = await ext.runtime.sendMessage({
    type: 'POPUP_ATTACH_TO_SLUG',
    url: activeTab.url,
    slug: currentArm.slug,
    title: currentArm.title,
  });
  attachArmedBtn.disabled = false;
  if (res && res.ok) {
    showStatus(`Attached "${res.filename}" as ${res.saved?.label || 'PDF'} to ${currentArm.slug}.`);
  } else {
    showStatus(res?.error || 'Could not attach PDF from this tab.', true);
  }
});

autoAttachBtn.addEventListener('click', async () => {
  if (!activeTab?.url) return;
  autoAttachBtn.disabled = true;
  hideCandidates();
  showStatus('Fetching PDF & matching Page 1 DOI / title against library...');
  const res = await ext.runtime.sendMessage({
    type: 'POPUP_AUTO_ATTACH',
    url: activeTab.url,
  });
  autoAttachBtn.disabled = false;
  if (res && res.ok && res.matched) {
    showStatus(`Matched (${res.match_method}) & attached as ${res.label} to "${res.title}".`);
  } else if (res && res.candidates && res.candidates.length > 0) {
    showStatus('Could not uniquely match automatically. Pick a paper below:', true);
    candBox.style.display = 'block';
    candList.innerHTML = '';
    for (const c of res.candidates) {
      const btn = document.createElement('button');
      btn.className = 'cand-btn';
      btn.textContent = `${c.title} (${c.venue || 'Preprint'})`;
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        showStatus(`Attaching to "${c.title}"...`);
        const r2 = await ext.runtime.sendMessage({
          type: 'POPUP_ATTACH_TO_SLUG',
          url: activeTab.url,
          slug: c.slug,
          title: c.title,
        });
        if (r2 && r2.ok) {
          hideCandidates();
          showStatus(`Attached "${r2.filename}" to "${c.title}".`);
        } else {
          showStatus(r2?.error || 'Attach failed.', true);
        }
      });
      candList.appendChild(btn);
    }
  } else {
    showStatus(res?.error || res?.reason || 'Not a direct PDF tab or no matching paper found.', true);
  }
});

saveInboxBtn.addEventListener('click', async () => {
  if (!activeTab?.url) return;
  saveInboxBtn.disabled = true;
  const res = await ext.runtime.sendMessage({
    type: 'POPUP_SAVE_INBOX',
    url: activeTab.url,
    title: activeTab.title || '',
  });
  saveInboxBtn.disabled = false;
  if (res && res.ok) {
    showStatus('Saved to Commonplace Quick Inbox (will be ingested on next inbox sweep).');
  } else {
    showStatus(res?.error || 'Could not save to Quick Inbox.', true);
  }
});

init();
