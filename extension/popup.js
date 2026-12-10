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
    } else {
      throw new Error('offline');
    }
  } catch {
    srvDot.className = 'dot err';
    srvText.textContent = 'Server offline';
  }
}

async function init() {
  await loadApiBase();
  await checkServer();

  // Current active tab
  const tabs = await ext.tabs.query({ active: true, currentWindow: true });
  activeTab = tabs[0] || null;
  tabTitleEl.textContent = activeTab ? activeTab.title || activeTab.url || 'Untitled tab' : 'No active tab';

  // Armed capture state
  currentArm = await ext.runtime.sendMessage({ type: 'GET_ARM_STATE' }).catch(() => null);
  if (currentArm) {
    armBox.style.display = 'block';
    armTitle.textContent = currentArm.title || currentArm.slug;
  }

  // Auto-close companion window preference
  try {
    const pref = await ext.storage.local.get('rfAutoClose');
    autoCloseChk.checked = pref && typeof pref.rfAutoClose === 'boolean' ? pref.rfAutoClose : true;
  } catch {
    autoCloseChk.checked = true;
  }
}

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
