# Commonplace PDF Catcher (Optional Cross-Browser Plugin)

A lightweight, **Manifest V3 WebExtension** that lets institutional/paywalled PDFs flow directly from publisher websites into your local Commonplace library (`http://127.0.0.1:8765`) — **skipping Finder and `~/Downloads`**.

> **100% optional & backward-compatible:** Commonplace works cleanly with zero errors if this extension is not installed. Installing it simply lights up **"Open & Catch PDF"** buttons on paper pages and deferred queue items, plus a toolbar clipper.

---

## Features
- **1-Click Import to Library:** Open the toolbar popup on any publisher article page, DOI landing page, arXiv/bioRxiv/PubMed page, or open PDF tab → inspects `citation_*` / JSON-LD / URL identifiers (or Page 1 on raw publisher PDF tabs), runs duplicate detection & topic suggestions against your local library, and imports metadata + PDF in one click with zero Inbox detours. **Star** and **Queue deep-read** are on by default (like Quick Inbox saves), so the next deep-read sweep adds the AI summary and assessment.
  - Uses the manifest `"scripting"` permission **only on demand** when you click the toolbar icon to read bibliographic meta tags and PDF links on the active tab.
- **Armed Catch ("Open & Catch PDF"):** Click **Open & Catch PDF** inside Commonplace → pops open a focused, side-by-side companion browser window right alongside Commonplace (using your browser's institutional SSO/VPN session) → when you click **Download PDF** (or view the PDF inline), the extension uploads the PDF straight to `POST /api/papers/<slug>/pdf` (Main Paper first, subsequent PDFs as Supplement), cancels the redundant `~/Downloads` copy *only after upload succeeds*, and automatically closes the side window & snaps focus back to Commonplace *(configurable via a checkbox in the toolbar popup if you want to stay open for Supplements)*.
- **1-Click Auto-Match on Any Open PDF Tab:** Click the toolbar icon on any PDF open in your browser → backend inspects Page 1 DOI / arXiv ID / title and attaches it automatically (or lets you pick from top candidates).
- **Quick Inbox Clipper:** Click **Save Page URL to Quick Inbox** on any article or blog post to drop it straight into `inbox_items`.

---

## Install (30 Seconds)

### Microsoft Edge
1. Open `edge://extensions`
2. Enable **Developer mode** (left sidebar)
3. Click **Load unpacked** and select this `extension/` folder.
4. Refresh Commonplace (`Cmd+R`) — **"Open & Catch PDF"** buttons appear automatically.

### Google Chrome / Brave / Arc
1. Open `chrome://extensions`
2. Enable **Developer mode** (top right)
3. Click **Load unpacked** and select this `extension/` folder.
4. Refresh Commonplace (`Cmd+R`).

### Apple Safari (macOS)
Safari packages WebExtensions into a small local Mac app wrapper via Xcode's standard converter:
```bash
./scripts/build-safari-extension.sh
```
Then build/run once in Xcode and enable **Commonplace PDF Catcher** under *Safari → Settings → Extensions* (note: Safari relies on inline PDF tab capture and the 1-click toolbar button; download cancellation is Chromium-specific).

---

## Server Setting (Test Instances)
The popup's **Server** field (bottom of the toolbar popup) sets which local Commonplace server the extension talks to. It defaults to `http://127.0.0.1:8765` and only accepts loopback addresses (`http://127.0.0.1:<port>` or `http://localhost:<port>`), so captured PDFs can never be sent off your machine. To try changes against the isolated test server from `scripts/test-server.sh`, load the extension in a separate browser profile and set Server to `http://127.0.0.1:8766`.

The local server only accepts writes from its own page, a local Vite dev server or a browser-extension origin; other websites get `403`.

**Troubleshooting:** the extension sends captured PDFs and imports to the **Server** address above, not to whichever Commonplace tab is open, so keep the two on the same port. If **Open & Catch PDF** buttons don't appear on a Commonplace page, reload the extension (`edge://extensions` or `chrome://extensions` → reload) and refresh the page: an unpacked extension keeps its old manifest until reloaded. The buttons only appear on papers without a PDF.
