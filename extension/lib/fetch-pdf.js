/**
 * Streaming session-authenticated PDF fetcher shared across Commonplace capture & import.
 * Enforces an explicit size cap and verifies the `%PDF-` signature within the first 1 KB
 * so HTML paywall/login redirects abort immediately.
 */
(function (root) {
  const DEFAULT_MAX_BYTES = 150 * 1024 * 1024;
  const PDF_MAGIC = [0x25, 0x50, 0x44, 0x46, 0x2d]; // "%PDF-"

  function findPdfSignature(bytes, limit) {
    const end = Math.min(bytes.length, limit) - PDF_MAGIC.length;
    for (let i = 0; i <= end; i += 1) {
      if (
        bytes[i] === PDF_MAGIC[0] &&
        bytes[i + 1] === PDF_MAGIC[1] &&
        bytes[i + 2] === PDF_MAGIC[2] &&
        bytes[i + 3] === PDF_MAGIC[3] &&
        bytes[i + 4] === PDF_MAGIC[4]
      ) {
        return true;
      }
    }
    return false;
  }

  function concatChunks(chunks, totalBytes) {
    const merged = new Uint8Array(totalBytes);
    let offset = 0;
    for (const c of chunks) {
      merged.set(c, offset);
      offset += c.byteLength;
    }
    return merged.buffer;
  }

  async function fetchPdfBytesWithSession(url, opts) {
    const maxBytes = (opts && opts.maxBytes) || DEFAULT_MAX_BYTES;
    const res = await fetch(url, { credentials: 'include', redirect: 'follow' });
    if (res.status === 401) {
      throw new Error('Sign in on the publisher page, then retry.');
    }
    if (res.status === 403) {
      throw new Error('Publisher refused — open the PDF tab and use Attach.');
    }
    if (!res.ok) {
      throw new Error(`Publisher returned HTTP ${res.status}`);
    }

    const contentLenHeader = res.headers && res.headers.get('content-length');
    if (contentLenHeader && Number(contentLenHeader) > maxBytes) {
      throw new Error(`PDF exceeds ${(maxBytes / (1024 * 1024)).toFixed(0)} MB limit.`);
    }

    let buf;
    if (res.body && typeof res.body.getReader === 'function') {
      const reader = res.body.getReader();
      const chunks = [];
      let total = 0;
      let magicChecked = false;
      const headProbe = [];

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (!value || !value.byteLength) continue;

        total += value.byteLength;
        if (total > maxBytes) {
          try { await reader.cancel(); } catch {}
          throw new Error(`PDF exceeds ${(maxBytes / (1024 * 1024)).toFixed(0)} MB limit.`);
        }

        chunks.push(value);
        if (!magicChecked) {
          for (let i = 0; i < value.length && headProbe.length < 1024; i += 1) {
            headProbe.push(value[i]);
          }
          if (findPdfSignature(headProbe, 1024)) {
            magicChecked = true;
          } else if (headProbe.length >= 1024) {
            try { await reader.cancel(); } catch {}
            throw new Error('URL did not return a valid PDF document (may require login or a direct PDF link).');
          }
        }
      }

      if (!magicChecked && !findPdfSignature(headProbe, 1024)) {
        throw new Error('URL did not return a valid PDF document (may require login or a direct PDF link).');
      }
      if (total < 1024) {
        throw new Error('Downloaded PDF appears incomplete or empty.');
      }
      buf = concatChunks(chunks, total);
    } else {
      buf = await res.arrayBuffer();
      const bytes = new Uint8Array(buf);
      if (bytes.byteLength < 1024 || !findPdfSignature(bytes, 1024)) {
        throw new Error('URL did not return a valid PDF document (may require login or a direct PDF link).');
      }
    }

    return { buf, finalUrl: res.url || url };
  }

  root.fetchPdfBytesWithSession = fetchPdfBytesWithSession;
})(globalThis);
