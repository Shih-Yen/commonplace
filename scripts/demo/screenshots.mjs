#!/usr/bin/env node
// Capture the README and User Guide screenshots from the demo library.
//
//   node scripts/demo/screenshots.mjs [--base http://127.0.0.1:8767] [--only 03-pdf-reader] [--browser PATH]
//
// Reads the page table in docs/assets/screenshots/README.md (File | Address | Then | Shows),
// opens each Address in a headless Chrome or Edge at 1440x900 and saves File next to the table.
// "Then" holds steps run after the page loads, separated by ";":
//   click 'Label'   a button, link or tab, matched by its text, title or aria-label
//   type 'text'     type into whatever has focus
//   scroll 'Text'   bring the first element containing Text to the top
//   wait 1500       pause (milliseconds)
// Serve the demo first (scripts/demo/seed_demo.py, then scripts/demo/serve_demo.sh). Port 8765,
// your live app, is refused: the steps click buttons, and that must never touch your library.
// Needs Node 22+ (built-in WebSocket) and Chrome, Edge or Chromium (or set CHROME_PATH).
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
const SHOTS = join(REPO, 'docs', 'assets', 'screenshots')
const WIDTH = 1440
const HEIGHT = 900
const SCALE = 1.25 // 1800x1125 PNGs: sharp on high-density screens at the README's 900px width

const args = process.argv.slice(2)
const opt = (name, fallback) => {
  const i = args.indexOf(name)
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback
}
const base = opt('--base', 'http://127.0.0.1:8767').replace(/\/$/, '')
const only = opt('--only', '')
if (new URL(base).port === '8765') {
  console.error('screenshots: refusing port 8765 (your live app). Serve the demo with scripts/demo/serve_demo.sh.')
  process.exit(1)
}

// ---- The page table ----
const unquote = (s) => s.trim().replace(/^`|`$/g, '').trim()
const rows = []
let cols = null
for (const line of readFileSync(join(SHOTS, 'README.md'), 'utf8').split('\n')) {
  if (!line.trim().startsWith('|')) {
    if (cols && rows.length) break
    continue
  }
  const cells = line.trim().replace(/^\||\|$/g, '').split('|').map(unquote)
  if (!cols) {
    if (cells[0] === 'File' && cells[1] === 'Address') cols = cells
    continue
  }
  if (/^:?-+:?$/.test(cells[0])) continue
  rows.push({ file: cells[0], address: cells[1], then: cells[2] || '' })
}
const pages = rows.filter((r) => !only || r.file.startsWith(only))
if (!pages.length) {
  console.error(`screenshots: no rows${only ? ` matching ${only}` : ''} in docs/assets/screenshots/README.md`)
  process.exit(1)
}

const steps = (then) =>
  (then.match(/(?:[^;']|'[^']*')+/g) || [])
    .map((s) => s.trim())
    .filter(Boolean)
    .map((s) => {
      const m = s.match(/^(click|type|scroll|wait)\s+(?:'([^']*)'|(\d+))$/)
      if (!m) throw new Error(`cannot read step: ${s}`)
      return { op: m[1], arg: m[2] ?? Number(m[3]) }
    })

// ---- A headless browser, driven over the DevTools protocol ----
const findBrowser = () => {
  const candidates = [
    opt('--browser', ''),
    process.env.CHROME_PATH || '',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/microsoft-edge',
  ]
  const found = candidates.find((p) => p && existsSync(p))
  if (!found) throw new Error('no Chrome, Edge or Chromium found; pass --browser PATH or set CHROME_PATH')
  return found
}

const profile = mkdtempSync(join(tmpdir(), 'commonplace-shots-'))
const browser = spawn(
  findBrowser(),
  [
    '--headless=new',
    '--remote-debugging-port=0',
    `--user-data-dir=${profile}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--hide-scrollbars',
    `--window-size=${WIDTH},${HEIGHT}`,
    'about:blank',
  ],
  { stdio: ['ignore', 'ignore', 'pipe'] },
)
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// Let the browser exit before removing its profile folder (it keeps writing to it until then).
const cleanup = async () => {
  if (browser.exitCode === null && browser.signalCode === null) {
    const exited = new Promise((r) => browser.once('exit', r))
    browser.kill()
    await Promise.race([exited, sleep(5000)])
  }
  rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
}

try {
  const wsUrl = await new Promise((res, rej) => {
    let buf = ''
    browser.stderr.on('data', (d) => {
      buf += d
      const m = buf.match(/DevTools listening on (ws:\/\/\S+)/)
      if (m) res(m[1])
    })
    browser.on('exit', (code) => rej(new Error(`browser exited (${code})`)))
    setTimeout(() => rej(new Error('browser did not start')), 20000)
  })
  const ws = new WebSocket(wsUrl)
  await new Promise((res, rej) => {
    ws.onopen = res
    ws.onerror = () => rej(new Error('could not connect to the browser'))
  })
  let nextId = 0
  const pending = new Map()
  const events = []
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id && pending.has(msg.id)) {
      const { res, rej } = pending.get(msg.id)
      pending.delete(msg.id)
      msg.error ? rej(new Error(msg.error.message)) : res(msg.result)
    } else events.forEach((f) => f(msg))
  }
  const send = (method, params = {}, sessionId) =>
    new Promise((res, rej) => {
      const id = ++nextId
      pending.set(id, { res, rej })
      ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }))
    })

  const { targetId } = await send('Target.createTarget', { url: 'about:blank' })
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
  const page = (method, params) => send(method, params, sessionId)
  await page('Page.enable')
  await page('Network.enable')
  await page('Emulation.setDeviceMetricsOverride', { width: WIDTH, height: HEIGHT, deviceScaleFactor: SCALE, mobile: false })

  // Network idle: no request in flight for half a second.
  const inflight = new Set()
  events.push((m) => {
    if (m.sessionId !== sessionId) return
    if (m.method === 'Network.requestWillBeSent') inflight.add(m.params.requestId)
    if (m.method === 'Network.loadingFinished' || m.method === 'Network.loadingFailed') inflight.delete(m.params.requestId)
  })
  const settle = async (timeout = 15000) => {
    const end = Date.now() + timeout
    let quietSince = Date.now()
    while (Date.now() < end) {
      await sleep(100)
      if (inflight.size) quietSince = Date.now()
      else if (Date.now() - quietSince >= 500) break
    }
    await sleep(400) // let the last render and any transition finish
  }
  const evaluate = async (expression) => {
    const { result, exceptionDetails } = await page('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
    if (exceptionDetails) throw new Error(exceptionDetails.text)
    return result.value
  }

  // Click the element you would hit: visible, on top (not under a drawer or dialog), matched by label.
  const clickJs = (label) => `(() => {
    const want = ${JSON.stringify(label.toLowerCase())}
    const names = (e) => [e.innerText, e.getAttribute('aria-label'), e.getAttribute('title')].map((v) => (v || '').trim().toLowerCase())
    const els = [...document.querySelectorAll('button, a, [role="button"], [role="tab"], summary, label')]
    const onTop = (e) => {
      const r = e.getBoundingClientRect()
      if (!r.width || !r.height) return false
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
      return !!hit && (hit === e || e.contains(hit))
    }
    const tries = [(n) => n === want, (n) => n.startsWith(want)]
    for (const ok of tries) {
      const matches = els.filter((e) => names(e).some(ok))
      let el = matches.find(onTop)
      if (!el) {
        for (const m of matches) {
          m.scrollIntoView({ block: 'center' })
          if (onTop(m)) { el = m; break }
        }
      }
      if (el) { el.click(); return true }
    }
    return false
  })()`
  const scrollJs = (text) => `(() => {
    const want = ${JSON.stringify(text)}
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    while (walker.nextNode()) {
      const el = walker.currentNode.parentElement
      if (walker.currentNode.textContent.includes(want) && el && el.getClientRects().length) {
        el.scrollIntoView({ block: 'start' })
        return true
      }
    }
    return false
  })()`

  for (const p of pages) {
    const url = base + (p.address.startsWith('/') ? p.address : `/${p.address}`)
    process.stdout.write(`${p.file}  ${url}${p.then ? `  then: ${p.then}` : ''} ... `)
    await page('Page.navigate', { url })
    await settle()
    for (const s of steps(p.then)) {
      if (s.op === 'wait') await sleep(s.arg)
      else if (s.op === 'type') await page('Input.insertText', { text: s.arg })
      else if (s.op === 'click' && !(await evaluate(clickJs(s.arg)))) throw new Error(`${p.file}: nothing to click labelled '${s.arg}'`)
      else if (s.op === 'scroll' && !(await evaluate(scrollJs(s.arg)))) throw new Error(`${p.file}: no text '${s.arg}' to scroll to`)
      await settle()
    }
    const { data } = await page('Page.captureScreenshot', { format: 'png' })
    writeFileSync(join(SHOTS, p.file), Buffer.from(data, 'base64'))
    console.log('saved')
  }
  ws.close()
} catch (err) {
  console.error(`\nscreenshots: ${err.message}`)
  process.exitCode = 1
} finally {
  await cleanup()
}
