/**
 * Commonplace — Lightweight Bridge Content Script.
 * Runs ONLY on the local Commonplace server: http://127.0.0.1:8765/* and http://localhost:8765/*
 * (plus :8766 for the isolated test server, see scripts/test-server.sh).
 * Announces extension presence to the React app and relays arm/capture messages.
 */
(function () {
  const ext = globalThis.browser || globalThis.chrome;
  if (!ext || !ext.runtime) return;

  function announce() {
    if (document.documentElement) {
      document.documentElement.dataset.rfExtension = '1';
      document.documentElement.dataset.rfExtensionVersion = '1.1.0';
    }
    window.dispatchEvent(new CustomEvent('rf-extension-ready', { detail: { version: '1.1.0' } }));
  }

  announce();
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', announce, { once: true });
  }

  // Forward messages from Commonplace web app -> background service worker
  window.addEventListener('message', (event) => {
    if (event.source !== window || !event.data || typeof event.data !== 'object') return;
    const { type } = event.data;
    if (type === 'RF_PING_EXTENSION') {
      announce();
      ext.runtime.sendMessage({ type: 'GET_ARM_STATE' }).then(
        (arm) => window.postMessage({ type: 'RF_ARM_STATE', arm }, window.location.origin),
        () => {},
      );
      return;
    }
    if (type === 'RF_ARM_CAPTURE' || type === 'RF_DISARM_CAPTURE') {
      ext.runtime.sendMessage(event.data).then(
        (res) => window.postMessage({ type: 'RF_ARM_ACK', ...(res || {}) }, window.location.origin),
        (err) =>
          window.postMessage(
            { type: 'RF_CAPTURE_ERROR', error: err?.message || 'Extension communication failed' },
            window.location.origin,
          ),
      );
    }
  });

  // Forward capture notifications from background service worker -> Commonplace web app
  ext.runtime.onMessage.addListener((msg) => {
    if (!msg || typeof msg !== 'object') return;
    if (
      msg.type === 'RF_CAPTURE_DONE' ||
      msg.type === 'RF_CAPTURE_ERROR' ||
      msg.type === 'RF_ARM_STATE' ||
      msg.type === 'RF_IMPORT_DONE'
    ) {
      window.postMessage(msg, window.location.origin);
    }
  });
})();
