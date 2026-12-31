#!/usr/bin/env node
/**
 * Browser smoke for the guided-mode phases (spec
 * docs/superpowers/specs/2026-09-27-guided-mode.md §8.4; path per phase).
 *
 *   cd pypsa-gui/frontend
 *   PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers node scripts/smoke-guided.mjs \
 *     --phase P22.9|P23|P24-BE|P24|P25|P26|P27a|P27b|P28|P29|P30|P31|P32|P33b [--template eh_datacenter] [--out <dir>] [--keep]
 *     [--self-test]   (P31 only: must FAIL with exit 1, by design — see P31 below)
 *
 * P24 walks the Guided hub design (spec §5) as a first-time user: the
 * template from /projects opens hubDesign at Site; Site rows match the
 * readiness body; Goal shows the pack default; Run → running → done → the
 * rail moves to Results with the §5.5 headline; Open full report; Improve
 * lists findings; "Let the assistant do this" sends the request (P25: a user
 * message, then the stub's confirmation card, declined); Check risks (FMEA) runs the sweep and opens the FMEA tab; the
 * hub_design tour walks its steps. Then the other two templates are created
 * from the Start card: the H2 hub (no goal → "No reliability goal…") and the
 * island microgrid (off-grid wording on Site, its own verdict). Live tables
 * are compared around every study and the sweep.
 *
 * P24-BE re-runs the P22.9 (Expert) path unchanged and, around its study,
 * checks GET /api/results/eh_review with curl: 204 before, `running` while
 * the study runs, `ok` with `stale:false` after (plan P24-BE gate row 5).
 * The transcript goes to <out>/eh_review-curl.txt.
 *
 * P25 (spec §6, §8.4; plan P25 row 5) — the assistant does the steps. The
 * stub model replies after a delay so a turn is visibly streaming. Data
 * center, Guided: Improve → "Let the assistant do this" → the request is a
 * user message sent once (a double click is deduped), the stream body carries
 * ui_context.ui_mode = guided and guided_step = improve and no attachments,
 * and the stub's recorded last user text contains "Guided mode is on"; a
 * second card click while that turn streams is queued, the stub's scripted
 * tool call (§6.6) renders a confirmation card, the user declines, and only
 * then is the queued request sent. The bubble shows a plain label with the
 * sent text in a collapsed Details, and the transcript never scrolls sideways
 * (gate B2). Expert: a typed message's body has no ui_mode and the recorded
 * text no addendum. The template's tags are stripped and suggest_eh_setup
 * (run through the stub) recovers them without writing anything. Gate B1: the
 * Site card's grid fix in Guided stops at an update_component card (write
 * tier) and a denial changes nothing; the same request in Expert applies
 * directly.
 *
 * P26 (spec §7 item 1) — the verification walkthrough, once per template in
 * a fresh first-time browser context: Guided stored before any project →
 * the switch shows Guided in the workbench → the template opens hub design
 * at Site → Site rows match readiness → Goal default → Run → running → done →
 * rail at Results → the §5.5 headline for the verdict actually observed
 * (recorded in <out>/p26-verdicts.json, never forced) → Improve (data
 * center: ≥ 1 finding, "Let the assistant do this" → confirmation card with
 * the plain header → decline; an export asks "Confirm: export a file") →
 * Check risks (FMEA) → FMEA tab with rows → Expert brings every sidebar
 * section and Results tab back → reload keeps Expert → Guided → reload keeps
 * Guided. Live buses / links / generators are compared around the study and
 * the sweep (only *_nom_opt may differ).
 *
 * P27a (deferred spec 2026-09-28 §1.5) — P22.9 (every step), then, in a
 * second Expert context on the same project: (a) a B/C sweep from the FMEA
 * tab; while it runs `PUT /api/network/buses/<bus>` → 409 `study_in_flight`,
 * and the same edit from the Properties panel → exactly one toast saying the
 * sweep "is running", the row unchanged; after the sweep the edit succeeds.
 * (b) stub branch 7 from the dock: the assistant creates a project from a
 * template and lists its buses in the SAME response — the transcript shows
 * the rebind, `/network/meta.loaded_project` is the new project, the second
 * tool returns a result (not `project_switched_mid_turn`), and a manual
 * save (Ctrl+S) answers 200 with no 409 in the console.
 *
 * P27b (deferred spec 2026-09-28 §2.5) — P22.9 and P26 (every step), then:
 * (a) restart: with the P22.9 data-center project open in an Expert tab,
 * only uvicorn is stopped (`stop`) and started again on the same RUN dirs;
 * once /api/health answers, another project is activated through the API.
 * The page is never reloaded. The tab shows `project-mismatch` naming both
 * projects within 10 s; a Properties-panel bus edit sends no PUT (one
 * `project_mismatch` refusal in the console); no autosave POST for 10 s;
 * Enter in the dock shows `chat-send-gate` and no /api/chat/stream leaves.
 * Reload → the banner goes, `meta.loaded_project` is the tab's project, the
 * same edit succeeds and Send is enabled again. (b) mid-study switch, Guided:
 * a study runs on the data-center project → the Start card's other template
 * is disabled with STUDY_RUNNING_SWITCH and the project does not change; once
 * the study is done the template opens project 2 with the P26 greeting, no
 * Improve list, and `fmea_modes` rows that are not project 1's. (c) FMEA
 * counts: the P26 settle loop stays the gate (spec §2.2: replaced only once
 * ten runs are stable); a one-shot read after the extra tick is logged.
 *
 * P28 (deferred spec 2026-09-28 §3.5) — P26 (every step), then the P22.9
 * send-gate step extended to the bound profile. (A) Expert, on the P26
 * microgrid project (no chat yet): a second `auth: none` profile
 * `smoke-stub-2` on the same stub port; pick it in the dropdown and send one
 * turn (the body carries `profile_id: smoke-stub-2`); make the built-in
 * Anthropic profile active (no key, not ready); reload → Send enabled with
 * text typed, no `chat-send-gate`, the dropdown shows `smoke-stub-2`,
 * `/chat/history.bound_profile_id === 'smoke-stub-2'`, `/chat/profiles` says
 * `chat_ready:false` for the Anthropic profile and `true` for both stubs
 * (local mode answers this route: the seeded local user). (B) the key offer,
 * on the P26 H2 project (empty transcript): with the Anthropic profile active
 * the offer and the Send gate show; picking `smoke-stub-2` (cross-wire
 * confirm) hides the offer and enables Send. (C) Guided, the H2 project after
 * its finished study: the greeting says the results are in Hub design; one
 * bus is edited (the review's `stale` flags a LATER SOLVE that cleared the
 * stored report, not an edit — the line is logged); a foreground solve
 * (`POST /api/simulation/run`) then clears the report and, on reload, the
 * greeting shows the stale sentence within 5 s. (D) a fresh template project
 * in Guided shows the C6 sentence; Expert on the same project keeps
 * "Not solved yet.".
 *
 * P32 (deferred spec 2026-09-28 §7.1, D-8 = (a)) — P25 (every step), then
 * stub branch 7 from the dock in two fresh contexts seeded with the P25
 * project as `network-diagram:current-project` and `ui-mode = expert`:
 * IMPLICIT Expert (no `ui-mode-explicit`) → after the turn the switch reads
 * Guided, `hub-card-site` is visible, the toast says "Active project: <name>",
 * the dock is still open and no `project-mismatch` banner shows; EXPLICIT
 * Expert (`ui-mode-explicit = 1`) → the switch stays Expert, no
 * `hub-card-site`.
 *
 * P30 (deferred spec 2026-09-28 §5.9) — P22.9 (every step; its project is
 * then renamed out of the way, as P27b does) and P24 (every step), with a
 * check on every tour step: a screenshot, the `guide-tour` box inside the
 * viewport and apart from the `guide-highlight` box (hub tour before, during
 * and after a study; the tagging tour). In the P22.9 tagging tour, started
 * from a bus, a Link is picked from the header search and its Edit form
 * opened → the counter reads 2/2 and the Link step shows. Then
 * `POST /api/simulation/preflight` on each template project → no
 * `gen_zero_costs` issue; and the New-project dialog's Blank tab shows
 * "Saved in a folder named after the project, under <scratch
 * PYPSAGUI_PROJECTS_ROOT>/" (the root only: gate B6-1).
 *
 * P31 (deferred spec 2026-09-28 §6) — P26 (every step), with one more check
 * on each template: right after "Created “<name>” from template" the toast's
 * box and the assistant's `chat-send` box, sampled every frame while both are
 * on screen, never intersect (C2). Then the re-gate B4 path (as in P24) on the
 * P26 data-center project, whose "no failing eh_study response after
 * recovery" check now counts real `/api/results/eh_study` responses with
 * status ≥ 500 (C4). `--self-test` installs one 500 route again after
 * recovery and drives one read through it: that run must print FAIL and exit
 * 1 (gate row 5 records it as "expected FAIL").
 *
 * It starts its own uvicorn (local mode, ANTHROPIC_API_KEY unset, app data
 * and projects under a scratch dir), Vite on 5173 and — after the send-gate
 * check — the OpenAI-wire stub model, then walks the phase path in a fresh
 * browser context, asserting on test ids. Every process it starts is stopped
 * on exit. Screenshots (and, on failure, the page console) go to --out.
 *
 * Playwright is not a dependency of this package: it is loaded by absolute
 * path (Node's ESM resolver ignores NODE_PATH), per spec §8.4.
 *
 * Exit codes: 0 pass · 1 app failure · 2 usage · 3 tooling failure (the
 * browser self-check, a busy port or a server that never came up).
 */
import { createRequire } from 'node:module'
import { execFileSync, spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'

process.env.PLAYWRIGHT_BROWSERS_PATH ??= '/opt/pw-browsers'
const PLAYWRIGHT = '/opt/node22/lib/node_modules/playwright'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const FRONTEND = path.resolve(HERE, '..')
const BACKEND = path.resolve(FRONTEND, '..', 'backend')
const REPO = path.resolve(FRONTEND, '..', '..')
const PYTHON = process.env.SMOKE_PYTHON
  ?? (fs.existsSync('/tmp/claude-0/venv/bin/python') ? '/tmp/claude-0/venv/bin/python' : 'python3')

const API = 'http://127.0.0.1:8000'
const WEB = 'http://127.0.0.1:5173'
const STUB_PORT = 11999
const STUB_PROFILE = 'smoke-stub'

const TEMPLATE_NAMES = {
  eh_datacenter: 'Data Center Energy Hub',
  eh_h2_hub: 'Industrial Hydrogen Hub',
  eh_microgrid: 'Island Microgrid',
}
const PHASES = new Set(['P22.9', 'P23', 'P24-BE', 'P24', 'P25', 'P26', 'P27a', 'P27b', 'P28', 'P29', 'P30', 'P31', 'P32', 'P33b'])

// ── args ────────────────────────────────────────────────────────────────────
function parseArgs(argv) {
  const out = { phase: null, template: 'eh_datacenter', keep: false, selfTest: false,
    out: path.join(os.tmpdir(), 'pypsa-gui-smoke') }
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]
    if (a === '--phase') out.phase = argv[++i]
    else if (a === '--template') out.template = argv[++i]
    else if (a === '--out') out.out = argv[++i]
    else if (a === '--keep') out.keep = true
    else if (a === '--self-test') out.selfTest = true
    else { console.error(`unknown argument ${a}`); process.exit(2) }
  }
  if (!PHASES.has(out.phase)) {
    console.error(`--phase must be one of ${[...PHASES].join(', ')} (later phases extend this script)`)
    process.exit(2)
  }
  if (out.selfTest && out.phase !== 'P31') {
    console.error('--self-test belongs to --phase P31 (deferred spec §6, C4)')
    process.exit(2)
  }
  if (!TEMPLATE_NAMES[out.template]) {
    console.error(`--template must be one of ${Object.keys(TEMPLATE_NAMES).join(', ')}`)
    process.exit(2)
  }
  return out
}
const args = parseArgs(process.argv.slice(2))
fs.mkdirSync(args.out, { recursive: true })
const RUN = path.join(args.out, `run-${new Date().toISOString().replace(/[:.]/g, '-')}`)
fs.mkdirSync(RUN, { recursive: true })

// ── reporting ───────────────────────────────────────────────────────────────
class ToolingError extends Error {}
const t0 = Date.now()
const secs = () => ((Date.now() - t0) / 1000).toFixed(1).padStart(6)
let stepNo = 0
function step(title) { console.log(`[${secs()}s] ${String(++stepNo).padStart(2, '0')} ${title}`) }
function ok(msg) { console.log(`           ok  ${msg}`) }
function info(msg) { console.log(`           ..  ${msg}`) }
function check(cond, msg) {
  if (!cond) throw new Error(`assertion failed: ${msg}`)
  ok(msg)
}
const shots = []
async function shot(page, name) {
  const file = path.join(args.out, `${String(shots.length + 1).padStart(2, '0')}-${name}.png`)
  await page.screenshot({ path: file, fullPage: false })
  shots.push(file)
  info(`screenshot ${file}`)
}

/** P30 (B4): the tour popover inside the viewport and apart from the
 *  highlight box; a screenshot of every step checked. */
async function tourBoxCheck(page, label) {
  const g = await page.evaluate(() => {
    const box = el => {
      if (!el) return null
      const r = el.getBoundingClientRect()
      return { top: r.top, left: r.left, bottom: r.bottom, right: r.right }
    }
    const tour = document.querySelector('[data-testid="guide-tour"]')
    return {
      tour: box(tour),
      hl: box(document.querySelector('[data-testid="guide-highlight"]')),
      placement: tour?.getAttribute('data-placement') ?? null,
      counter: (tour?.querySelector('div')?.textContent ?? '').trim(),
      vw: window.innerWidth, vh: window.innerHeight,
    }
  })
  const t = g.tour
  check(!!t && t.top >= 0 && t.left >= 0 && t.bottom <= g.vh && t.right <= g.vw,
    `${label}: guide-tour inside the viewport (${t ? `${Math.round(t.left)},${Math.round(t.top)}–${Math.round(t.right)},${Math.round(t.bottom)}` : 'none'} of ${g.vw}×${g.vh}, ${g.placement})`)
  if (g.hl) {
    const apart = t.right <= g.hl.left || t.left >= g.hl.right || t.bottom <= g.hl.top || t.top >= g.hl.bottom
    check(apart, `${label}: guide-tour ∩ guide-highlight = ∅`)
  } else {
    info(`${label}: no highlight (target not on screen)`)
  }
  await shot(page, `p30-tour-${label}`)
  return g
}

// ── processes ───────────────────────────────────────────────────────────────
const procs = []
function start(name, cmd, argv, opts) {
  const log = fs.openSync(path.join(RUN, `${name}.log`), 'a')
  const p = spawn(cmd, argv, { ...opts, detached: true, stdio: ['ignore', log, log] })
  procs.push({ name, p })
  info(`started ${name} (pid ${p.pid}), log ${path.join(RUN, `${name}.log`)}`)
  return p
}
async function stopAll() {
  for (const { name, p } of procs.reverse()) {
    if (p.exitCode !== null || p.signalCode !== null) continue
    try { process.kill(-p.pid, 'SIGTERM') } catch { /* gone */ }
    for (let i = 0; i < 40 && p.exitCode === null && p.signalCode === null; i++) await sleep(100)
    if (p.exitCode === null && p.signalCode === null) {
      try { process.kill(-p.pid, 'SIGKILL') } catch { /* gone */ }
    }
    console.log(`           stopped ${name}`)
  }
}
/** Stop ONE started process (its process group, SIGTERM → SIGKILL as
 *  `stopAll` does) and drop it from `procs`, so `stopAll` never touches it
 *  again. `stopAll` itself cannot serve here: it stops everything and
 *  reverses `procs` in place. */
async function stop(name) {
  const i = procs.findIndex(x => x.name === name && x.p.exitCode === null && x.p.signalCode === null)
  if (i < 0) throw new ToolingError(`no running process named ${name}`)
  const { p } = procs[i]
  try { process.kill(-p.pid, 'SIGTERM') } catch { /* gone */ }
  for (let k = 0; k < 40 && p.exitCode === null && p.signalCode === null; k++) await sleep(100)
  if (p.exitCode === null && p.signalCode === null) {
    try { process.kill(-p.pid, 'SIGKILL') } catch { /* gone */ }
    for (let k = 0; k < 40 && p.exitCode === null && p.signalCode === null; k++) await sleep(100)
  }
  procs.splice(i, 1)
  console.log(`           stopped ${name} (pid ${p.pid})`)
}
for (const sig of ['SIGINT', 'SIGTERM']) {
  process.on(sig, () => { void stopAll().then(() => process.exit(130)) })
}

async function portFree(port) {
  try {
    await fetch(`http://127.0.0.1:${port}/`, { signal: AbortSignal.timeout(1000) })
    return false
  } catch (e) {
    return e?.cause?.code === 'ECONNREFUSED'
  }
}
async function waitFor(url, what, timeoutMs, accept = r => r.ok) {
  const until = Date.now() + timeoutMs
  while (Date.now() < until) {
    try {
      const r = await fetch(url, { signal: AbortSignal.timeout(3000) })
      if (accept(r)) return r
    } catch { /* not up yet */ }
    await sleep(500)
  }
  throw new ToolingError(`${what} did not answer ${url} within ${timeoutMs / 1000}s`)
}

// ── HTTP helpers ────────────────────────────────────────────────────────────
async function api(method, route, body) {
  const r = await fetch(`${API}${route}`, {
    method,
    headers: body ? { 'content-type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  const text = await r.text()
  if (!r.ok) throw new Error(`${method} ${route} → ${r.status}: ${text.slice(0, 300)}`)
  return text ? JSON.parse(text) : null
}

const TABLES = ['buses', 'links', 'generators']
async function snapshotTables() {
  const snap = {}
  for (const t of TABLES) snap[t] = await api('GET', `/api/network/${t}`)
  return snap
}
/** Whole-row differences, `*_nom_opt` excluded (spec §2.1 accepted deviation). */
function tableDiffs(before, after) {
  const diffs = []
  let nomOpt = 0
  for (const t of TABLES) {
    const a = new Map(before[t].map(r => [r.name, r]))
    const b = new Map(after[t].map(r => [r.name, r]))
    for (const name of new Set([...a.keys(), ...b.keys()])) {
      const x = a.get(name), y = b.get(name)
      if (!x || !y) { diffs.push(`${t}/${name}: ${x ? 'removed' : 'added'}`); continue }
      for (const k of new Set([...Object.keys(x), ...Object.keys(y)])) {
        if (JSON.stringify(x[k]) === JSON.stringify(y[k])) continue
        if (/_nom_opt$/.test(k)) { nomOpt++; continue }
        diffs.push(`${t}/${name}.${k}: ${JSON.stringify(x[k])} → ${JSON.stringify(y[k])}`)
      }
    }
  }
  return { diffs, nomOpt }
}

// ── P24-BE: GET /api/results/eh_review with curl (plan gate row 5) ─────────
const reviewTranscript = []
function curlReview() {
  const url = `${API}/api/results/eh_review`
  const out = execFileSync('curl', ['-sS', '-w', '\n%{http_code}', url], { encoding: 'utf8' })
  const nl = out.lastIndexOf('\n')
  const status = Number(out.slice(nl + 1))
  const body = out.slice(0, nl)
  reviewTranscript.push(`$ curl -sS -w '\\n%{http_code}' ${url}`,
    body.length > 600 ? `${body.slice(0, 600)}… (${body.length} bytes)` : body, String(status), '')
  return { status, json: body ? JSON.parse(body) : null }
}
function saveReviewTranscript() {
  if (!reviewTranscript.length) return
  const f = path.join(args.out, 'eh_review-curl.txt')
  fs.writeFileSync(f, reviewTranscript.join('\n'))
  info(`eh_review transcript ${f}`)
}

// ── the stub model (every phase, spec §8.4 step 2) ─────────────────────────
async function activateStubProfile({ replyDelayMs = 0 } = {}) {
  // SMOKE_STUB: a stub script to use instead of the committed one (a
  // reviewer's scratch probe, or a branch not landed yet).
  // A phase that runs two base phases (P27b = P22.9 + P26) reuses the stub
  // the first one started — a second one could not bind the port.
  if (!procs.some(x => x.name === 'stub' && x.p.exitCode === null && x.p.signalCode === null)) {
    start('stub', PYTHON, [process.env.SMOKE_STUB ?? path.join(BACKEND, 'smoke', 'stub_openai_endpoint.py')],
      { cwd: BACKEND, env: { ...process.env, STUB_REPLY_DELAY_MS: String(replyDelayMs) } })
  }
  await waitFor(`http://127.0.0.1:${STUB_PORT}/v1/models`, 'stub model', 30_000)
  await api('PUT', `/api/chat/settings/llm/profiles/${STUB_PROFILE}`, {
    label: 'Smoke stub', preset: 'custom', wire: 'openai',
    base_url: `http://127.0.0.1:${STUB_PORT}/v1`, model: 'stub-model',
    tools: true, vision: false, auth: 'none', fallback_model: null, max_output_tokens: null,
  })
  await api('POST', '/api/chat/settings/llm/active', { profile_id: STUB_PROFILE })
  stubSeenBase = (await stubRequests()).length
  const h = await api('GET', '/api/chat/health')
  check(h.chat_ready === true && h.active_profile?.id === STUB_PROFILE,
    `health: active_profile=${h.active_profile?.id} chat_ready=true`)
}

// What the stub model received (test-only route, §6.6): per request the last
// user text and the raw payload.
let stubSeenBase = 0
async function stubRequests() {
  const r = await fetch(`http://127.0.0.1:${STUB_PORT}/_stub/requests`)
  if (!r.ok) throw new Error(`stub /_stub/requests → ${r.status}`)
  return r.json()
}

// Seeds localStorage once per context, before the app's first script runs
// (the store decides the Guided/Expert mode at import). Later navigations in
// the same context keep whatever the app itself wrote since.
async function seedStorageOnce(context, entries) {
  await context.addInitScript((kv) => {
    try {
      if (localStorage.getItem('smoke:seeded') === '1') return
      for (const [k, v] of Object.entries(kv)) localStorage.setItem(k, v)
      localStorage.setItem('smoke:seeded', '1')
    } catch { /* about:blank has no storage */ }
  }, entries)
}

// ── the P22.9 path (spec §2.11) ─────────────────────────────────────────────
async function phaseP229(browser, { reviewChecks = false } = {}) {
  const consoleLines = []
  const requests = []
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  // P22.9 is the Expert flow. Since P23 a fresh profile is a first-time user
  // and starts in Guided (spec §3.2), where the sidebar's Results entry this
  // path clicks is hidden — so this context is a user who chose Expert.
  await seedStorageOnce(context, {
    'network-diagram:ui-mode': 'expert',
    'network-diagram:ui-mode-explicit': '1',
  })
  const page = await context.newPage()
  page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
  page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
  page.on('request', r => requests.push(r.url()))
  const byId = id => page.locator(`[data-testid="${id}"]`)
  // The sidebar's "Results" item (the header's overlay toggle shares the name).
  const resultsNav = () => page.getByRole('button', { name: 'Results', exact: true }).first()

  async function openDockInput() {
    const input = byId('chat-input')
    // The dock remembers its open state; wait for whichever is on screen.
    await page.waitForSelector(
      '[data-testid="chat-input"]:visible, [data-testid="companion-compose"]:visible',
      { timeout: 30_000 })
    if (!(await input.isVisible().catch(() => false))) {
      await byId('companion-compose').click()
    }
    await input.waitFor({ state: 'visible', timeout: 15_000 })
    await input.fill('hello')
  }

  try {
    // (a) the send gate, BEFORE any stub profile exists (spec §2.11, review B6)
    step('send gate with the default profile and no API key')
    const h0 = await api('GET', '/api/chat/health')
    info(`health: active_profile=${h0.active_profile?.id} chat_ready=${h0.chat_ready}`)
    check(h0.chat_ready === false, 'GET /api/chat/health reports chat_ready:false')
    await page.goto(`${WEB}/projects`, { waitUntil: 'domcontentloaded' })
    await openDockInput()
    const send = byId('chat-send')
    await page.waitForFunction(
      () => document.querySelector('[data-testid="chat-send"]')?.disabled === true,
      null, { timeout: 15_000 })
    check(await send.isDisabled(), 'chat-send is disabled with text typed')
    check((await send.getAttribute('title')) === 'Add an API key first (Settings → Assistant)',
      'chat-send carries the "Add an API key first" hint')
    check(await byId('chat-send-gate').isVisible(), 'the key form is shown inline (chat-send-gate)')
    await shot(page, 'send-gate-disabled')

    // (b) only now: the stub model, as an auth:none profile, activated
    step('stub profile activated → Send enabled')
    await activateStubProfile()
    await page.reload({ waitUntil: 'domcontentloaded' })
    await openDockInput()
    await page.waitForFunction(
      () => document.querySelector('[data-testid="chat-send"]')?.disabled === false,
      null, { timeout: 15_000 })
    check(await byId('chat-send').isEnabled(), 'chat-send is enabled')
    check(!(await byId('chat-send-gate').isVisible().catch(() => false)), 'no inline key form')
    await byId('chat-input').fill('')
    await shot(page, 'send-enabled-stub')

    // (c) template from /projects → the workbench opens (obstacle 2)
    step(`template ${args.template} from /projects opens the workbench`)
    await page.getByRole('button', { name: /From template/ }).first().click()
    await byId('new-project-wizard').waitFor({ state: 'visible', timeout: 15_000 })
    await page.getByRole('button', { name: new RegExp(TEMPLATE_NAMES[args.template]) }).click()
    await page.waitForURL(/\/app\?project=/, { timeout: 60_000 })
    const project = new URL(page.url()).searchParams.get('project')
    check(Boolean(project), `navigated to /app?project=${project}`)
    await resultsNav().waitFor({ timeout: 30_000 })
    check((await byId('ui-mode-expert').getAttribute('aria-pressed')) === 'true',
      'Expert mode (explicit choice) survives creating the template project')
    check(!(await byId('new-project-wizard').isVisible().catch(() => false)), 'wizard closed')
    check(!(await page.getByRole('button', { name: /^Resume/ }).isVisible().catch(() => false)),
      'no "Resume" step on the way in')
    await shot(page, 'workbench-opened')
    check(!requests.some(u => u.includes('/api/projects/unclaimed')),
      'local mode never requested /api/projects/unclaimed (bug 7)')

    const before = await snapshotTables()
    info(`live tables: ${TABLES.map(t => `${t}=${before[t].length}`).join(' ')}`)

    if (reviewChecks) {
      step('P24-BE: GET /api/results/eh_review before any study → 204')
      const r0 = curlReview()
      check(r0.status === 204 && r0.json === null, `eh_review ${r0.status} with an empty body`)
    }

    // Results → Adequacy → Energy Hub reference design → Run (recommended)
    step('Results → Adequacy → "Energy Hub reference design" → Run')
    await resultsNav().click()
    await page.getByRole('button', { name: 'Adequacy', exact: true }).click()
    const toggle = byId('eh-reference-design-toggle')
    await toggle.waitFor({ timeout: 30_000 })
    check((await toggle.textContent()).includes('Energy Hub reference design'),
      'section header reads "Energy Hub reference design"')
    if (!(await byId('eh-run').isVisible().catch(() => false))) await toggle.click()
    await byId('eh-template-banner').waitFor({ timeout: 30_000 })
    ok('template banner shown')
    await byId('eh-run').click()
    await byId('eh-readiness-paused').waitFor({ timeout: 30_000 })
    check(await byId('eh-template-banner').isVisible(), 'template banner stays while the study runs')
    await shot(page, 'study-running')
    if (reviewChecks) {
      step('P24-BE: GET /api/results/eh_review during the study → 200 running')
      const rec = await api('GET', '/api/results/eh_study')
      info(`eh_study status at this moment: ${rec?.status}`)
      const r1 = curlReview()
      check(r1.status === 200 && r1.json?.status === 'running',
        `eh_review ${r1.status} status=${r1.json?.status}`)
      check(typeof r1.json?.message === 'string' && r1.json.message.length > 0,
        `running message: "${r1.json?.message}"`)
    }

    step('study finishes → finished cue → report in view')
    const cue = byId('eh-study-finished-cue')
    await cue.waitFor({ state: 'visible', timeout: 10 * 60_000 })
    const study = await api('GET', '/api/results/eh_study')
    check(study?.status === 'done', `study status done (${study?.archetype})`)
    check((await cue.textContent()).trim() === 'Study finished — view report', 'cue text')
    if (reviewChecks) {
      step('P24-BE: GET /api/results/eh_review after the study → 200 ok, stale:false')
      const r2 = curlReview()
      check(r2.status === 200 && r2.json?.status === 'ok', `eh_review ${r2.status} status=${r2.json?.status}`)
      check(r2.json?.stale === false, `stale=${r2.json?.stale} (source "${r2.json?.source}")`)
      check(Array.isArray(r2.json?.findings) && r2.json?.summary
        && r2.json.summary.archetype === study?.archetype,
        `summary.archetype=${r2.json?.summary?.archetype}, ${r2.json?.findings?.length} findings, ` +
        `verdict=${r2.json?.summary?.verdict}`)
    }
    await shot(page, 'finished-cue')
    await cue.click()
    await sleep(1200)  // smooth scroll
    const inView = await page.evaluate(() => {
      const el = document.querySelector('[data-testid="eh-report"]')
      if (!el) return false
      const r = el.getBoundingClientRect()
      return r.top >= -2 && r.top < window.innerHeight
    })
    check(inView, 'eh-report scrolled into view')
    check(!(await cue.isVisible().catch(() => false)), 'cue hides after the click')
    await shot(page, 'report-in-view')

    step('verdict next step')
    const verdict = byId('eh-certification-verdict')
    const hasVerdict = await verdict.isVisible().catch(() => false)
    const v = hasVerdict ? await verdict.getAttribute('data-verdict') : null
    info(`certification verdict: ${v ?? '(none rendered)'}${hasVerdict ? ` — "${(await verdict.innerText()).trim()}"` : ''}`)
    if (v === 'pass') {
      check(!(await byId('eh-certification-next').isVisible().catch(() => false)),
        'pass → no next line')
    } else {
      const next = byId('eh-certification-next')
      await next.scrollIntoViewIfNeeded()
      const text = (await next.textContent()).trim()
      check(text.startsWith('Next: '), `next line: "${text}"`)
    }
    const okChip = page.locator('[data-testid^="eh-section-"][data-status="ok"]').first()
    if (await okChip.count()) {
      const cls = await okChip.getAttribute('class')
      check(cls.includes('text-success') && !cls.includes('text-accent'), '"ok" chip uses the success tone')
    }
    await shot(page, 'verdict-next')

    step('live tables after the study (only *_nom_opt may differ)')
    const afterStudy = tableDiffs(before, await snapshotTables())
    info(`*_nom_opt changes: ${afterStudy.nomOpt}`)
    check(afterStudy.diffs.length === 0,
      `buses/links/generators equal after the study${afterStudy.diffs.length ? `: ${afterStudy.diffs.slice(0, 5).join('; ')}` : ''}`)

    // FMEA sweep (bug 3's trigger)
    step('FMEA sweep → live tables equal')
    await page.getByRole('button', { name: 'FMEA', exact: true }).click()
    await byId('fmea-sweep').click()
    const until = Date.now() + 10 * 60_000
    let sweep = null
    await sleep(1000)
    while (Date.now() < until) {
      sweep = await api('GET', '/api/results/fmea_sweep')
      if (sweep && sweep.status !== 'running') break
      await sleep(1000)
    }
    check(sweep?.status === 'done', `sweep status done (base_restored=${sweep?.base_restored})`)
    // The API says done; wait until the tab's own 2 s poll has caught up
    // (button back to "Run B/C sweep" and class-B rows in the table) before
    // the screenshot — `fmea-table` alone already existed before the sweep.
    await page.waitForFunction(() => {
      const btn = document.querySelector('[data-testid="fmea-sweep"]')
      const classB = [...document.querySelectorAll('[data-testid="fmea-table"] tbody tr')]
        .some(tr => tr.querySelectorAll('td')[1]?.textContent?.trim() === 'B')
      return btn && !btn.disabled && btn.textContent.includes('Run B/C sweep') && classB
    }, null, { timeout: 30_000 })
    ok('FMEA tab shows the finished sweep (button re-enabled, class-B rows)')
    await shot(page, 'fmea-after-sweep')
    const afterSweep = tableDiffs(before, await snapshotTables())
    info(`*_nom_opt changes: ${afterSweep.nomOpt}`)
    check(afterSweep.diffs.length === 0,
      `buses/links/generators equal after the sweep${afterSweep.diffs.length ? `: ${afterSweep.diffs.slice(0, 5).join('; ')}` : ''}`)
    const status = await api('GET', '/api/simulation/status')
    info(`simulation status after the sweep: dispatch=${status.dispatch} condition=${status.condition}`)
    // Bug 2: the sweep's completion re-reads the status the greeting shows,
    // so the dock must no longer say "Not solved yet." (nor claim "Solved —").
    const solve = byId('chat-launch-solve')
    await page.waitForFunction(() => {
      const t = document.querySelector('[data-testid="chat-launch-solve"]')?.textContent ?? ''
      return t !== '' && t !== 'Not solved yet.'
    }, null, { timeout: 15_000 }).catch(() => {})
    const greeting = ((await solve.textContent().catch(() => '')) ?? '').trim()
    info(`dock greeting: "${greeting}"`)
    check(greeting !== '' && greeting !== 'Not solved yet.', 'greeting is not "Not solved yet." after the sweep')
    if (status.dispatch === 'fresh' && status.condition == null) {
      check(greeting.startsWith('The network carries dispatch from a study re-solve'),
        'greeting names the study re-solve (no foreground solve recorded)')
    }
    await shot(page, 'greeting-after-sweep')

    // Tagging tour (obstacle 3)
    step('"How to tag the network" → Properties on a bus, Edit, coach mark on eh-bus-fields')
    await page.getByRole('button', { name: 'Adequacy', exact: true }).click()
    await toggle.waitFor({ timeout: 30_000 })
    if (!(await byId('eh-tagging-guide-button').isVisible().catch(() => false))) await toggle.click()
    await byId('eh-tagging-guide-button').click()
    const tour = page.locator('[data-testid="guide-tour"][data-step-target="eh-bus-fields"]')
    await tour.waitFor({ state: 'visible', timeout: 30_000 })
    check(await byId('eh-bus-fields').isVisible(), 'eh-bus-fields rendered (Bus card in Edit)')
    check(!(await byId('props-edit-bus').isVisible().catch(() => false)), 'Bus card is in Edit mode')
    check(!(await byId('eh-reference-design-panel').isVisible().catch(() => false)),
      'Results panel closed for the tour')
    await byId('guide-highlight').waitFor({ state: 'visible', timeout: 5_000 })
    ok('coach mark highlight drawn')
    check(!(await byId('guide-step-missing').isVisible().catch(() => false)),
      'no "not on screen" note')
    info(`tour title: ${(await byId('guide-step-title').innerText()).trim()}`)
    await shot(page, 'tagging-tour-bus-fields')
    if (args.phase === 'P30') await p30TaggingLinkStep(page)
    return { project }
  } catch (e) {
    try { await shot(page, 'FAILURE') } catch { /* page gone */ }
    const logFile = path.join(args.out, 'FAILURE-console.log')
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  } finally {
    saveReviewTranscript()
    await context.close()
  }
}

// ── the P23 path (spec §3, plan P23 gate item 5) ───────────────────────────
const MODE_KEY = 'network-diagram:ui-mode'
const EXPLICIT_KEY = 'network-diagram:ui-mode-explicit'
// PROJECT rows Guided hides (spec §3.5); Save / Recent / Projects home stay.
const GUIDED_HIDDEN_PROJECT_ROWS = ['Project info', 'Snapshots', 'Scenarios', 'Duplicate project',
  'Export bundle', 'Workspace panel']

async function phaseP23(browser) {
  const consoleLines = []
  const opened = []
  async function freshPage(seed) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
    opened.push(context)
    if (seed) await seedStorageOnce(context, seed)
    const page = await context.newPage()
    page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
    page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
    return page
  }
  let page = null
  const byId = id => page.locator(`[data-testid="${id}"]`)
  const stored = () => page.evaluate(([m, e]) => ({
    mode: localStorage.getItem(m), explicit: localStorage.getItem(e),
  }), [MODE_KEY, EXPLICIT_KEY])
  const pressed = async m => (await byId(`ui-mode-${m}`).getAttribute('aria-pressed')) === 'true'
  const sidebar = () => page.locator('aside').first()
  const resultsTabIds = () => page.evaluate(() =>
    [...document.querySelectorAll('[data-testid^="results-tab-"]')]
      .map(el => el.getAttribute('data-testid').slice('results-tab-'.length)))

  // A template creates a project under the template's fixed name, and a
  // second creation of the same template on one backend is a 409 — so each
  // creation in this path uses its own template.
  async function fromTemplate(templateId) {
    await page.goto(`${WEB}/projects`, { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: /From template/ }).first().click()
    await byId('new-project-wizard').waitFor({ state: 'visible', timeout: 15_000 })
    await page.getByRole('button', { name: new RegExp(TEMPLATE_NAMES[templateId]) }).click()
    await page.waitForURL(/\/app\?project=/, { timeout: 60_000 })
    const name = new URL(page.url()).searchParams.get('project') ?? TEMPLATE_NAMES[templateId]
    await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 30_000 })
    return name
  }
  async function blank(name) {
    await page.goto(`${WEB}/projects`, { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: 'New project', exact: true }).first().click()
    await byId('new-project-wizard').waitFor({ state: 'visible', timeout: 15_000 })
    const input = page.getByPlaceholder('my_project')
    await input.fill(name)
    await input.press('Enter')
    await page.waitForURL(/\/app\?project=/, { timeout: 60_000 })
    const got = new URL(page.url()).searchParams.get('project') ?? name
    await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 30_000 })
    return got
  }
  async function palette(title) {
    await page.keyboard.press('Control+k')
    await page.getByPlaceholder(/Type a command/i).fill(title)
    await page.getByText(title, { exact: true }).first().click()
  }
  async function assertGuidedChrome() {
    check(await pressed('guided') && !(await pressed('expert')), 'ui-mode-guided is pressed')
    check((await byId('sidebar-assistant').count()) === 0, 'sidebar: no Assistant button (the companion is the one entry)')
    check(await byId('sidebar-hub-design').isVisible(), 'sidebar: Hub design shown')
    check(await byId('sidebar-section-project').isVisible(), 'sidebar: PROJECT shown')
    for (const id of ['sidebar-section-data', 'sidebar-section-simulation', 'sidebar-mode-switcher']) {
      check((await byId(id).count()) === 0, `sidebar: ${id} not in the DOM`)
    }
    for (const label of GUIDED_HIDDEN_PROJECT_ROWS) {
      check((await sidebar().getByRole('button', { name: label, exact: true }).count()) === 0,
        `sidebar: "${label}" not in the DOM`)
    }
    for (const label of ['Save', 'Projects home']) {
      check(await sidebar().getByRole('button', { name: label, exact: true }).first().isVisible(),
        `sidebar: "${label}" shown`)
    }
    check((await sidebar().getByRole('button', { name: 'Solve Queue' }).count()) === 0,
      'sidebar: Solve Queue row not in the DOM')
  }
  async function assertExpertChrome() {
    check(await pressed('expert') && !(await pressed('guided')), 'ui-mode-expert is pressed')
    for (const id of ['sidebar-section-project', 'sidebar-section-data', 'sidebar-section-simulation',
      'sidebar-mode-switcher']) {
      check(await byId(id).isVisible(), `sidebar: ${id} visible`)
    }
    check((await byId('sidebar-hub-design').count()) === 0, 'sidebar: no Hub design row')
    for (const label of [...GUIDED_HIDDEN_PROJECT_ROWS, 'Solve Queue']) {
      check(await sidebar().getByRole('button', { name: label }).first().isVisible(),
        `sidebar: "${label}" shown`)
    }
  }

  try {
    step('stub model profile (every phase)')
    await activateStubProfile()

    // ── A. first-time user ───────────────────────────────────────────────
    step('fresh profile (first-time user) → Guided, persisted implicitly')
    page = await freshPage()
    await page.goto(`${WEB}/projects`, { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: 'New project', exact: true }).first().waitFor({ timeout: 30_000 })
    const s0 = await stored()
    check(s0.mode === 'guided' && s0.explicit === null,
      `first load stored ui-mode=${s0.mode}, explicit=${s0.explicit}`)
    await shot(page, 'p23-first-time-projects')

    step(`first-time user creates ${args.template} → Guided workbench, hubDesign open`)
    const others = Object.keys(TEMPLATE_NAMES).filter(t => t !== args.template)
    const tpl1 = await fromTemplate(args.template)
    info(`project ${tpl1}`)
    await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 30_000 })
    ok('hub-design-panel auto-opened')
    await assertGuidedChrome()
    await shot(page, 'p23-guided-template-hubdesign')

    step('Guided Results shows exactly adequacy + FMEA (via the palette)')
    await palette('Open results panel')
    await byId('results-tab-adequacy').waitFor({ state: 'visible', timeout: 30_000 })
    const guidedTabs = await resultsTabIds()
    check(JSON.stringify(guidedTabs) === JSON.stringify(['adequacy', 'fmea']),
      `results tabs: ${guidedTabs.join(', ')}`)
    await shot(page, 'p23-guided-results-two-tabs')

    step('a hidden panel stays reachable through the palette')
    await palette('Open solver settings')
    await page.getByText('Solver settings', { exact: true }).first().waitFor({ state: 'visible', timeout: 15_000 })
    ok('Solver settings panel opened in Guided')
    await shot(page, 'p23-guided-palette-solver')

    step('switch to Expert → everything back')
    await palette('Open results panel')
    await byId('results-tab-adequacy').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('ui-mode-expert').click()
    await byId('sidebar-section-data').waitFor({ state: 'visible', timeout: 10_000 })
    await assertExpertChrome()
    const expertTabs = await resultsTabIds()
    check(expertTabs.length >= 12 && ['dispatch', 'prices', 'adequacy', 'fmea', 'asset'].every(t => expertTabs.includes(t)),
      `results tabs back (${expertTabs.length}): ${expertTabs.join(', ')}`)
    const s1 = await stored()
    check(s1.mode === 'expert' && s1.explicit === '1', `stored ui-mode=${s1.mode}, explicit=${s1.explicit}`)
    await shot(page, 'p23-expert-everything')

    step('reload keeps the explicit Expert choice')
    await page.reload({ waitUntil: 'domcontentloaded' })
    await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('sidebar-section-data').waitFor({ state: 'visible', timeout: 30_000 })
    await assertExpertChrome()
    await sleep(1000)
    check((await byId('hub-design-panel').count()) === 0, 'Expert never auto-opens hubDesign')
    await shot(page, 'p23-expert-after-reload')

    step('explicit Expert creates a blank and a template project → stays Expert')
    const blankX = await blank('smoke_p23_explicit_blank')
    info(`project ${blankX}`)
    await byId('sidebar-section-data').waitFor({ state: 'visible', timeout: 30_000 })
    check(await pressed('expert'), 'blank project: still Expert')
    const tplX = await fromTemplate(others[0])
    info(`project ${tplX}`)
    await byId('sidebar-section-data').waitFor({ state: 'visible', timeout: 30_000 })
    check(await pressed('expert'), 'template project: still Expert')
    await sleep(1000)
    check((await byId('hub-design-panel').count()) === 0, 'no hubDesign auto-open in Expert')
    const s2 = await stored()
    check(s2.mode === 'expert' && s2.explicit === '1', `stored ui-mode=${s2.mode}, explicit=${s2.explicit}`)
    await shot(page, 'p23-explicit-expert-new-project')

    // ── B. existing user (implicit Expert) → blank project ────────────────
    step('existing user (seeded current-project) → Expert, nothing written')
    page = await freshPage({ 'network-diagram:current-project': blankX })
    await page.goto(`${WEB}/app`, { waitUntil: 'domcontentloaded' })
    await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 30_000 })
    check(await pressed('expert'), 'existing user starts in Expert')
    const s3 = await stored()
    check(s3.mode === null && s3.explicit === null, `nothing stored (ui-mode=${s3.mode})`)
    await shot(page, 'p23-existing-user-expert')

    step('implicit Expert creates a blank project → Guided')
    const blankI = await blank('smoke_p23_implicit_blank')
    info(`project ${blankI}`)
    await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 30_000 })
    await assertGuidedChrome()
    const s4 = await stored()
    check(s4.mode === 'guided' && s4.explicit === null, `stored ui-mode=${s4.mode}, explicit=${s4.explicit}`)
    await shot(page, 'p23-implicit-blank-guided')

    // ── C. existing user (implicit Expert) → template project ─────────────
    step(`implicit Expert creates ${others[1]} → Guided, hubDesign open`)
    page = await freshPage({ 'network-diagram:current-project': blankX })
    await page.goto(`${WEB}/app`, { waitUntil: 'domcontentloaded' })
    await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 30_000 })
    check(await pressed('expert'), 'existing user starts in Expert')
    const tplI = await fromTemplate(others[1])
    info(`project ${tplI}`)
    await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 30_000 })
    await assertGuidedChrome()
    await shot(page, 'p23-implicit-template-guided')

    step('Guided hidden panel is pruned on switching; closing hubDesign is respected')
    await byId('ui-mode-expert').click()
    await byId('sidebar-section-simulation').waitFor({ state: 'visible', timeout: 10_000 })
    await sidebar().getByRole('button', { name: 'Solver Settings' }).first().click()
    await page.getByText('Solver settings', { exact: true }).first().waitFor({ state: 'visible', timeout: 15_000 })
    await byId('ui-mode-guided').click()
    await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 10_000 })
    ok('solver settings → hubDesign on switching to Guided')
    await page.getByTitle('Close (Esc)').first().click()
    await sleep(1500)
    check((await byId('hub-design-panel').count()) === 0, 'closed hubDesign stays closed')
    await shot(page, 'p23-guided-closed-hubdesign')

    // ── D. Guided entry points (gate P23 B2/B3, spec §10 addendum) ─────────
    step('Expert on Results → switch to Guided → Results stays; closing it opens no hubDesign')
    await byId('ui-mode-expert').click()
    await page.reload({ waitUntil: 'domcontentloaded' })
    await byId('sidebar-section-simulation').waitFor({ state: 'visible', timeout: 30_000 })
    await sidebar().getByRole('button', { name: 'Results', exact: true }).first().click()
    await byId('results-tab-adequacy').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('ui-mode-guided').click()
    await byId('sidebar-hub-design').waitFor({ state: 'visible', timeout: 10_000 })
    check(await byId('results-tab-adequacy').isVisible(), 'Results stays open on switching to Guided')
    await page.getByTitle('Close (Esc)').first().click()
    await sleep(1500)
    check((await byId('hub-design-panel').count()) === 0,
      'no hubDesign after closing a panel that was open in Guided (the project counts as auto-opened)')

    step('Guided: Properties "View results" → Asset Detail as a temporary advanced tab')
    const gens = await api('GET', '/api/network/generators')
    check(gens.length > 0, `network has generators (${gens.length})`)
    const gen = gens[0].name
    await page.keyboard.press('Control+k')
    await page.getByPlaceholder(/Type a command/i).fill(gen)
    await page.getByText(gen, { exact: true }).first().click()
    await page.getByRole('button', { name: 'View results' }).first().click()
    const assetTab = byId('results-tab-asset')
    await assetTab.waitFor({ state: 'visible', timeout: 30_000 })
    check((await assetTab.getAttribute('data-advanced')) === 'true', 'Asset Detail tab is marked advanced')
    check((await assetTab.getAttribute('class')).includes('border-accent'), 'Asset Detail is the active tab')
    check(/advanced/i.test(await assetTab.innerText()), 'the chip reads "Advanced"')
    const withChip = await resultsTabIds()
    check(JSON.stringify(withChip) === JSON.stringify(['adequacy', 'fmea', 'asset']),
      `strip: ${withChip.join(', ')}`)
    await shot(page, 'p23-guided-asset-detail-advanced')
    await byId('results-tab-adequacy').click()
    await sleep(300)
    const afterPick = await resultsTabIds()
    check(JSON.stringify(afterPick) === JSON.stringify(['adequacy', 'fmea']),
      `picking Adequacy removes the advanced tab (${afterPick.join(', ')})`)

    step('Guided: tagging tour from Results → Properties bus card, not hubDesign')
    const toggle = byId('eh-reference-design-toggle')
    await toggle.waitFor({ timeout: 30_000 })
    if (!(await byId('eh-tagging-guide-button').isVisible().catch(() => false))) await toggle.click()
    await byId('eh-tagging-guide-button').click()
    const tour = page.locator('[data-testid="guide-tour"][data-step-target="eh-bus-fields"]')
    await tour.waitFor({ state: 'visible', timeout: 30_000 })
    await sleep(800)
    check((await byId('hub-design-panel').count()) === 0, 'hubDesign did not open over the tour')
    check(await byId('eh-bus-fields').isVisible(), 'eh-bus-fields rendered (Bus card in Edit)')
    await byId('guide-highlight').waitFor({ state: 'visible', timeout: 5_000 })
    ok('coach mark highlight drawn')
    check(!(await byId('guide-step-missing').isVisible().catch(() => false)), 'no "not on screen" note')
    check(await pressed('guided'), 'still Guided')
    await shot(page, 'p23-guided-tagging-tour')
  } catch (e) {
    try { if (page) await shot(page, 'FAILURE') } catch { /* page gone */ }
    const logFile = path.join(args.out, 'FAILURE-console.log')
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  } finally {
    for (const c of opened) await c.close().catch(() => {})
  }
}

// ── the P24 path (spec §5, plan P24-FE gate item 5) ────────────────────────
// Guided names components in plain words (UX S6, G1): a mirror of
// src/utils/displayName.ts and hubDesign/headline.ts `riskName`, so the smoke
// checks the rendered text (a Node script cannot import the TS modules).
const DN_ACRONYMS = { ac: 'AC', dc: 'DC', it: 'IT', pv: 'PV', h2: 'H2', ups: 'UPS', ev: 'EV',
  hv: 'HV', mv: 'MV', lv: 'LV', bess: 'BESS', chp: 'CHP', ccgt: 'CCGT', ocgt: 'OCGT',
  poc: 'PoC', co2: 'CO₂', lng: 'LNG' }
function displayName(id) {
  if (!id || /\s|[A-Z]/.test(id)) return id
  return id.split(/[_-]+/).filter(Boolean)
    .map((w, i) => DN_ACRONYMS[w] ?? (i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w)).join(' ')
}
function riskName(name) {
  const cm = /^common_mode:(.+)$/.exec(name)
  return cm ? `${cm[1].split(',').map(displayName).join(' and ')} failing together` : displayName(name)
}

// The §5.5 headline, recomputed from the review / report bodies the app
// read, so the smoke checks the rendered sentence character for character.
function expectedHeadline(review, report) {
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null)
  const g = v => String(Number(v.toPrecision(6)))
  const s = review.summary ?? {}
  const verdict = typeof s.verdict === 'string' ? s.verdict : null
  const lole = num(s.mc_lole_h_per_year) ?? num(report?.mc_lole_h)
  const target = num(s.target_lole_h)
  const rows = report?.sections?.fmea_top?.payload?.rows ?? []
  const cert = report?.sections?.certification?.payload ?? {}
  if (verdict === 'fail' && lole != null && target != null) {
    const top = rows[0] ? riskName(String(rows[0].name || rows[0].mode_id)) : "the plan's energy limit"
    return `Reliability goal not reached: about ${lole.toFixed(0)} h/yr of shortfall vs a ${g(target)} h/yr goal — driven by ${top}`
  }
  if (verdict === 'inconclusive' && target != null) {
    let ci = null
    const yrs = num(cert.horizon_years)
    if (Array.isArray(cert.lole_ci) && yrs && yrs > 0) ci = [cert.lole_ci[0] / yrs, cert.lole_ci[1] / yrs]
    if (!ci) {
      for (const f of review.findings ?? []) {
        const raw = f.evidence?.lole_ci_per_horizon
        if (Array.isArray(raw)) { ci = raw; break }
      }
    }
    if (ci) return `Reliability goal not decided: the shortfall estimate (${ci[0].toFixed(0)}–${ci[1].toFixed(0)} h/yr) straddles the ${g(target)} h/yr goal. Run the study again: it now draws outages until the goal is decided.`
  }
  if (verdict === 'pass' && lole != null && target != null) {
    return lole < 0.05 ? `Reliability goal reached: no shortfall expected, under the ${g(target)} h/yr goal.`
      : `Reliability goal reached: about ${lole.toFixed(1)} h/yr of shortfall, under the ${g(target)} h/yr goal.`
  }
  if (lole != null && target == null) {
    return lole < 0.05 ? 'No reliability goal set: the study expects no shortfall. Set a goal to get a verdict.'
      : `No reliability goal set: the study reports ${lole.toFixed(1)} h/yr of shortfall. Set a goal to get a verdict.`
  }
  if (lole == null && target == null) {
    return 'No reliability goal set for this site, so the study gave no verdict: set an allowed shortfall in section 8, Scenarios & optimisation, to get one.'
  }
  const note = report?.sections?.certification?.note
  return `Reliability goal not decided: ${note ? String(note) : 'the reliability check was not part of this run.'}`
}

// The Site card's four rows against the readiness body (P24, P26).
async function readinessFor(templateId, archetype) {
  const meta = await api('GET', `/api/projects/${encodeURIComponent(TEMPLATE_NAMES[templateId])}/eh_template`)
  const po = { ...(meta?.pack_overrides ?? {}) }
  if (archetype !== 'weak_flexible') { delete po.import_p_nom_mw; delete po.import_energy_mwh_per_year }
  const q = new URLSearchParams({ archetype })
  if (Object.keys(po).length) q.set('pack_overrides', JSON.stringify(po))
  return api('GET', `/api/results/eh_readiness?${q}`)
}

async function checkSiteRows(page, templateId, archetype) {
  const byId = id => page.locator(`[data-testid="${id}"]`)
  const textOf = async id => ((await byId(id).textContent()) ?? '').trim()
  await byId('hub-site-grid').waitFor({ state: 'visible', timeout: 60_000 })
  check((await byId('hub-site-type').inputValue()) === archetype, `site type = ${archetype}`)
  const r = await readinessFor(templateId, archetype)
  const grid = await textOf('hub-site-grid')
  const critical = await textOf('hub-site-critical')
  const strength = await textOf('hub-site-strength')
  const outage = await textOf('hub-site-outage')
  info(`Site: ${grid} | ${critical} | ${strength} | ${outage}`)
  for (const l of r.import.links) check(grid.includes(displayName(l)), `grid row names ${displayName(l)}`)
  if (archetype === 'off_grid') {
    check(/island/.test(grid) && !/\d MW/.test(grid), 'off-grid: the tie is "normally open", no MW rating shown (N4)')
    check(!/without/.test(outage), 'off-grid: the open tie is not reported as missing outage data (N4)')
    check((await byId('hub-site-fix-grid').count()) === 0 && (await byId('hub-site-fix-outage').count()) === 0,
      'off-grid: no grid / outage fix buttons')
  } else if (r.import_p_nom_mw != null) {
    check(grid.includes(`(${Number(r.import_p_nom_mw.toPrecision(6))} MW)`), `grid row shows ${r.import_p_nom_mw} MW`)
  }
  for (const b of r.critical_buses) check(critical.includes(displayName(b)), `critical row names ${displayName(b)}`)
  const wantStrength = r.scr.status === 'ok' ? 'data present'
    : r.scr.status === 'not_required' ? 'not needed'
      : /fills in after the run/.test(r.scr.note ?? '') ? 'final after the run' : 'data missing'
  check(strength.includes(wantStrength), `strength row: scr ${r.scr.status} → "${wantStrength}"`)
  check(outage.includes(`${r.outage_units.count} units`), `outage row: ${r.outage_units.count} units`)
  return r
}

async function phaseP24(browser) {
  const consoleLines = []
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()
  page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
  page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
  const byId = id => page.locator(`[data-testid="${id}"]`)
  const railState = async s => byId(`hub-rail-step-${s}`).getAttribute('data-state')
  const waitRail = (s, state, timeout = 30_000) => page.waitForFunction(([id, st]) =>
    document.querySelector(`[data-testid="${id}"]`)?.getAttribute('data-state') === st,
  [`hub-rail-step-${s}`, state], { timeout })
  const textOf = async id => ((await byId(id).textContent()) ?? '').trim()
  const verdicts = {}

  const checkSite = (templateId, archetype) => checkSiteRows(page, templateId, archetype)

  async function runStudy(label, { expectLole, tourWhileRunning = false }) {
    await byId('hub-rail-step-goal').click()
    await byId('hub-goal-lole').waitFor({ state: 'visible', timeout: 15_000 })
    await page.waitForFunction(v =>
      document.querySelector('[data-testid="hub-goal-lole"]')?.value === v, expectLole, { timeout: 30_000 })
    ok(`Goal shows the pack default "${expectLole}"`)
    await page.waitForFunction(() => /€[\d,]+ per MWh/.test(
      document.querySelector('[data-testid="hub-goal-voll"]')?.textContent ?? ''), null, { timeout: 15_000 })
    info(`VOLL line: ${await textOf('hub-goal-voll')}`)
    await shot(page, `p24-${label}-goal`)
    const before = await snapshotTables()
    await byId('hub-goal-run').click()
    await byId('hub-goal-running').waitFor({ state: 'visible', timeout: 30_000 })
    check(await byId('hub-rail-spinner').isVisible(), 'rail spinner on Goal while running')
    // Results is never locked (#285): it says "running" itself; Improve waits.
    check(await railState('results') === 'todo' && await railState('improve') === 'blocked',
      'Results open, Improve blocked while running')
    const runText = await textOf('hub-goal-running')
    check(runText.startsWith('Studying…') && !/poll|get_adequacy_results/.test(runText),
      `running text is the card's own: "${runText}" (N3)`)
    await shot(page, `p24-${label}-running`)
    if (tourWhileRunning) {
      // Gate B2: the tour's rail clicks are not manual moves, so the jump to
      // Results still happens when the study finishes after the tour.
      info('walking the tour while the study runs')
      await walkTour(PRE_STUDY_TOUR)
    }
    await byId('hub-card-results').waitFor({ state: 'visible', timeout: 10 * 60_000 })
    check(await railState('results') === 'current', 'done → the rail moved to Results (auto-advance)')
    const study = await api('GET', '/api/results/eh_study')
    check(study?.status === 'done', `study done (${study?.archetype})`)
    const review = await api('GET', '/api/results/eh_review')
    const report = study.report ?? await api('GET', '/api/results/eh_reference_design')
    await byId('hub-results-verdict').waitFor({ state: 'visible', timeout: 30_000 })
    const got = await textOf('hub-results-verdict')
    const want = expectedHeadline(review, report)
    verdicts[label] = { verdict: review.summary?.verdict ?? null, headline: got }
    info(`verdict=${review.summary?.verdict} stale=${review.stale}`)
    check(got === want, `headline (§5.5): "${got}"`)
    check(review.stale === false && (await byId('hub-results-stale').count()) === 0, 'no stale banner')
    const diffs = tableDiffs(before, await snapshotTables())
    check(diffs.diffs.length === 0, `buses/links/generators equal after the study (*_nom_opt changes: ${diffs.nomOpt})`)
    await shot(page, `p24-${label}-results`)
    return { review, report }
  }

  async function walkTour(expectTargets) {
    await byId('hub-guide-button').click()
    const seen = []
    for (let i = 0; i < 20; i++) {
      const tour = byId('guide-tour')
      await tour.waitFor({ state: 'visible', timeout: 15_000 })
      const target = await tour.getAttribute('data-step-target')
      await sleep(250)   // a reveal renders on the next commit (GuidedTour retries after 60 ms)
      const missing = await byId('guide-step-missing').isVisible().catch(() => false)
      check(!missing, `tour step ${seen.length + 1}: ${target} on screen`)
      if (args.phase === 'P30') await tourBoxCheck(page, `hub-${++tourShots}-${target}`)
      seen.push(target)
      const next = byId('guide-next')
      const last = ((await next.textContent()) ?? '').trim() === 'Done'
      await next.click()
      if (last) break
      await page.waitForFunction(t =>
        document.querySelector('[data-testid="guide-tour"]')?.getAttribute('data-step-target') !== t,
      target, { timeout: 10_000 })
    }
    check(JSON.stringify(seen) === JSON.stringify(expectTargets), `tour walked ${seen.length} steps: ${seen.join(', ')}`)
    return seen
  }

  let tourShots = 0
  const PRE_STUDY_TOUR = ['hub-rail', 'hub-start-templates', 'hub-site-readiness', 'hub-site-type',
    'hub-goal-lole', 'hub-goal-run']

  try {
    step('stub model profile (every phase)')
    await activateStubProfile()

    // ── 1. Start: the data center from /projects, first-time user ────────
    step('fresh profile → Guided; data center template → workbench with hub-design-panel at Site')
    await page.goto(`${WEB}/projects`, { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: /From template/ }).first().waitFor({ timeout: 30_000 })
    check(await page.evaluate(k => localStorage.getItem(k), MODE_KEY) === 'guided', 'first-time user is Guided')
    await page.getByRole('button', { name: /From template/ }).first().click()
    await byId('new-project-wizard').waitFor({ state: 'visible', timeout: 15_000 })
    await page.getByRole('button', { name: new RegExp(TEMPLATE_NAMES.eh_datacenter) }).click()
    await page.waitForURL(/\/app\?project=/, { timeout: 60_000 })
    await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('hub-card-site').waitFor({ state: 'visible', timeout: 30_000 })
    check(await railState('site') === 'current' && await railState('start') === 'done',
      'rail: Start ✓, Site current')
    check(await railState('results') === 'todo', 'Results open (not run yet) before a study')
    check((await page.getByTitle(/queues the solve/).count()) === 0, 'Guided: no idle "Run LOPF" in the header')
    await shot(page, 'p24-dc-opened-at-site')

    step('hub_design tour before any study (gate B2): every shown step on screen, no dead end')
    await walkTour(PRE_STUDY_TOUR)
    await byId('hub-rail-step-site').click()

    step('Start card: three templates, the project\'s provenance')
    await byId('hub-rail-step-start').click()
    await byId('hub-start-templates').waitFor({ state: 'visible', timeout: 15_000 })
    const tplCount = await page.locator('[data-testid^="hub-start-template-"]').count()
    check(tplCount === 3, `${tplCount} energy-hub templates offered`)
    const prov = await textOf('hub-start-provenance')
    check(prov.includes(TEMPLATE_NAMES.eh_datacenter) && /synthetic|example/i.test(prov),
      `provenance: "${prov.slice(0, 120)}…"`)
    await shot(page, 'p24-dc-start-card')

    // ── 2. Site ───────────────────────────────────────────────────────────
    step('Site: grid link, critical bus, strength, outage count from readiness')
    await byId('hub-rail-step-site').click()
    await checkSite('eh_datacenter', 'weak_flexible')
    await shot(page, 'p24-dc-site')

    // ── 3–5. Goal → running → Results ─────────────────────────────────────
    step('Goal (pack default) → Run → running → done → Results headline')
    const dc = await runStudy('dc', { expectLole: '3' })
    const cost = await textOf('hub-results-cost').catch(() => '')
    check(cost.startsWith('Yearly cost of this design (before any shortfall costs)') && !/goal/i.test(cost),
      `cost line (gate B1): "${cost}"`)
    const risks = await page.locator('[data-testid^="hub-results-risks-"]').count()
    info(`risks shown: ${risks}; gaps: ${await byId('hub-results-gaps').count() ? await textOf('hub-results-gaps') : '(none)'}`)

    step('Open full report → Results → Adequacy, eh-report scrolled into view')
    await byId('hub-results-open-report').click()
    await byId('eh-report').waitFor({ state: 'visible', timeout: 30_000 })
    await sleep(1200)
    const inView = await page.evaluate(() => {
      const r = document.querySelector('[data-testid="eh-report"]')?.getBoundingClientRect()
      return !!r && r.top >= -2 && r.top < window.innerHeight
    })
    check(inView, 'eh-report in view')
    check((await byId('results-tab-adequacy').getAttribute('class')).includes('border-accent'), 'Adequacy tab active')
    await shot(page, 'p24-dc-full-report')
    await byId('sidebar-hub-design').click()
    await byId('hub-card-results').waitFor({ state: 'visible', timeout: 15_000 })

    // ── 6. Improve ────────────────────────────────────────────────────────
    step('Improve lists the high / medium findings; Why; Let the assistant do this sends (P25) → card → decline')
    await byId('hub-rail-step-improve').click()
    await byId('hub-improve-list').waitFor({ state: 'visible', timeout: 15_000 })
    const items = await byId('hub-improve-list').locator(':scope > li').count()
    const hm = dc.review.findings.filter(f => f.severity === 'high' || f.severity === 'medium')
    check(items >= 1 && items === hm.length, `${items} findings listed (${hm.map(f => f.id).join(', ')})`)
    const withAction = hm.find(f => f.actions?.length)
    const first = withAction ?? hm[0]
    await byId(`hub-improve-why-${first.id}`).click()
    check(/technical evidence/i.test(await textOf(`hub-improve-evidence-${first.id}`)), 'Why shows the technical evidence')
    if (withAction) {
      // Since P25 the button SENDS (§5.7): the §5.7 text becomes a user
      // message, the stub's scripted call a confirmation card; decline it.
      await byId(`hub-improve-do-${withAction.id}`).click()
      const want = `Run the tool ${withAction.actions[0].tool} with exactly these arguments: ${JSON.stringify(withAction.actions[0].args)}`
      await page.waitForFunction(w => [...document.querySelectorAll('[data-testid="chat-message"][data-role="user"]')]
        .some(m => (m.textContent ?? '').includes(w)), want, { timeout: 15_000 })
      ok('the §5.7 action text was sent as a user message')
      await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 30_000 })
      ok('the stub\'s scripted call rendered a confirmation card')
      await shot(page, 'p24-dc-improve-delegate-card')
      await byId('chat-confirm-deny').click()
      await byId('chat-confirmation-card').waitFor({ state: 'detached', timeout: 30_000 })
      ok('declined')
    } else {
      info('no high / medium finding carries an action on this run')
    }
    await shot(page, 'p24-dc-improve')

    // ── 7. Check risks (FMEA) ─────────────────────────────────────────────
    step('Check risks (FMEA) runs the sweep → FMEA tab with rows; live tables equal')
    const beforeSweep = await snapshotTables()
    await byId('hub-improve-fmea').click()
    await byId('hub-improve-fmea-started').waitFor({ state: 'visible', timeout: 30_000 })
    const until = Date.now() + 10 * 60_000
    let sweep = null
    await sleep(1000)
    while (Date.now() < until) {
      sweep = await api('GET', '/api/results/fmea_sweep')
      if (sweep && sweep.status !== 'running') break
      await sleep(1000)
    }
    check(sweep?.status === 'done', `sweep done (base_restored=${sweep?.base_restored})`)
    await byId('hub-improve-open-fmea').click()
    await byId('results-tab-fmea').waitFor({ state: 'visible', timeout: 30_000 })
    // P29 (B2): Guided shows the class as "Link outage" (the letter is the
    // Expert word); either marks a class-B row.
    await page.waitForFunction(() =>
      [...document.querySelectorAll('[data-testid="fmea-table"] tbody tr')]
        .some(tr => ['B', 'Link outage'].includes(tr.querySelectorAll('td')[1]?.textContent?.trim())),
    null, { timeout: 30_000 })
    check((await byId('results-tab-fmea').getAttribute('class')).includes('border-accent'), 'FMEA tab active with class-B rows')
    const sweepDiffs = tableDiffs(beforeSweep, await snapshotTables())
    check(sweepDiffs.diffs.length === 0, `buses/links/generators equal after the sweep (*_nom_opt changes: ${sweepDiffs.nomOpt})`)
    await shot(page, 'p24-dc-fmea-tab')

    // ── tour ──────────────────────────────────────────────────────────────
    step('hub_design tour after a study: walked from Results, then from Improve')
    await byId('sidebar-hub-design').click()
    await byId('hub-rail-step-results').click()
    await byId('hub-card-results').waitFor({ state: 'visible', timeout: 15_000 })
    await walkTour([...PRE_STUDY_TOUR, 'hub-results-verdict'])
    await byId('hub-rail-step-improve').click()
    await byId('hub-card-improve').waitFor({ state: 'visible', timeout: 15_000 })
    await walkTour([...PRE_STUDY_TOUR, 'hub-improve-list', 'hub-improve-fmea'])
    await shot(page, 'p24-dc-after-tour')

    // ── other verdict paths: the H2 hub (no goal) from the Start card ─────
    step('Start card → Industrial Hydrogen Hub (strong grid, no goal)')
    await byId('hub-rail-step-start').click()
    await byId('hub-start-template-eh_h2_hub').click()
    await page.waitForFunction(n =>
      (document.querySelector('[data-testid="hub-start-provenance"]')?.textContent ?? '').includes(n)
      || document.querySelector('[data-testid="hub-card-site"]') !== null, TEMPLATE_NAMES.eh_h2_hub, { timeout: 60_000 })
    await waitRail('site', 'current', 60_000)
    check(await railState('results') === 'todo', 'new project: Results back to not run yet')
    await checkSite('eh_h2_hub', 'strong_grid')
    await shot(page, 'p24-h2-site')
    await runStudy('h2', { expectLole: '' , tourWhileRunning: true })
    check(verdicts.h2.headline === 'No reliability goal set for this site, so the study gave no verdict: set an allowed shortfall in section 8, Scenarios & optimisation, to get one.',
      'H2 hub (no goal, no shortfall number): the decided §5.5 sentence')

    // ── off-grid wording: the island microgrid from the Start card ────────
    step('Start card → Island Microgrid (off-grid wording, its own verdict)')
    await byId('hub-rail-step-start').click()
    await byId('hub-start-template-eh_microgrid').click()
    await waitRail('site', 'current', 60_000)
    await page.waitForFunction(() =>
      (document.querySelector('[data-testid="hub-site-type"]')?.value) === 'off_grid', null, { timeout: 60_000 })
    await checkSite('eh_microgrid', 'off_grid')
    await shot(page, 'p24-mg-site-offgrid')
    await runStudy('mg', { expectLole: '3' })

    info(`verdicts: ${JSON.stringify(verdicts)}`)

    // ── re-gate B4: the first eh_study read fails (P31 C4: real counter) ──
    await b4StudyReadFailure(browser, TEMPLATE_NAMES.eh_datacenter, consoleLines)
  } catch (e) {
    try { await shot(page, 'FAILURE') } catch { /* page gone */ }
    const logFile = path.join(args.out, 'FAILURE-console.log')
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  } finally {
    await context.close()
  }
}

/**
 * Re-gate B4 (P24), counter made real in P31 (C4): the first `eh_study` read
 * of a freshly opened project answers 500 → the hub shows its error line and
 * Retry, requests stay bounded, no toast; Retry after the 500 is lifted
 * recovers. After recovery every `/api/results/eh_study` response is watched
 * (`page.on('response')`) and one with status ≥ 500 fails the run. Before
 * P31 the check compared a counter that only the (already removed) route
 * handler incremented, so it could never fail.
 *
 * `selfTest` (the `--self-test` flag): after recovery one 500 route is
 * installed again and one request is driven through it, so the counter must
 * see it and the run must print FAIL and exit 1 — by design. The app sends
 * no `eh_study` read of its own while no study runs (it polls only a running
 * study), so the request is a `fetch` from the page; it goes through the same
 * routing and response events as the app's own reads.
 */
async function b4StudyReadFailure(browser, project, consoleLines, { selfTest = false } = {}) {
  step('B4: eh_study answers 500 on a freshly opened project → error line + Retry, bounded requests, no toasts')
  const ctx2 = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  try {
    const p2 = await ctx2.newPage()
    p2.on('console', m => consoleLines.push(`[b4:${m.type()}] ${m.text()}`))
    const by2 = id => p2.locator(`[data-testid="${id}"]`)
    let n = 0
    const fail = r => { n++; return r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom"}' }) }
    // P31 (C4): what the browser actually sends and receives, counted only
    // once recovery is confirmed.
    const isStudyRead = url => new URL(url).pathname === '/api/results/eh_study'
    let watching = false
    const after = { requests: 0, failing: [] }
    p2.on('request', req => { if (watching && isStudyRead(req.url())) after.requests++ })
    p2.on('response', res => {
      if (watching && isStudyRead(res.url()) && res.status() >= 500) after.failing.push(res.status())
    })
    await p2.route('**/api/results/eh_study', fail)
    await p2.goto(`${WEB}/app?project=${encodeURIComponent(project)}`, { waitUntil: 'domcontentloaded' })
    await by2('hub-load-error').waitFor({ state: 'visible', timeout: 60_000 })
    check(/could not be read/.test(await by2('hub-load-error').textContent()), 'plain error line shown')
    await by2('hub-card-site').waitFor({ state: 'visible', timeout: 15_000 })
    ok('the Site card renders under the error line (not "Loading the project…")')
    const n0 = n
    await sleep(10_000)
    const burst = n - n0
    check(burst <= 2, `eh_study requests in the 10 s after the error: ${burst} (total ${n})`)
    check((await p2.getByText('Loading the project…').count()) === 0, 'no "Loading the project…"')
    const toasts = await p2.locator('[role="status"]').filter({ hasText: 'boom' }).count()
    check(toasts === 0, `error toasts for the failed read: ${toasts}`)
    await shot(p2, 'p24-b4-study-500-error-line')
    await p2.unroute('**/api/results/eh_study', fail)
    await by2('hub-load-retry').click()
    await by2('hub-load-error').waitFor({ state: 'detached', timeout: 30_000 })
    // P33b (changed assertion): once the read recovers, the hub opens on the
    // step the flow names for the record it now reads (§5.4). Before P33b a
    // re-activated project had lost its study record (OPEN-ITEMS 10a), so
    // this was always Site; a project whose study survives opens at Results.
    const rec = (await rawApi('GET', '/api/results/eh_study')).json
    const hasResults = rec?.status === 'done' || (rec?.status === 'aborted' && !!rec?.report)
    const card = hasResults ? 'hub-card-results' : 'hub-card-site'
    await by2(card).waitFor({ state: 'visible', timeout: 15_000 })
    ok(`Retry recovers once the 500 is lifted: error line gone, ${card} shown (study record: ${rec?.status ?? 'none'})`)
    watching = true
    if (selfTest) {
      info('--self-test: one 500 route is installed again AFTER recovery; this run must FAIL (exit 1) by design')
      await p2.route('**/api/results/eh_study', fail)
      const st = await p2.evaluate(() => fetch('/api/results/eh_study').then(r => r.status))
      info(`--self-test: the driven eh_study read answered ${st}`)
    }
    await sleep(4_000)
    watching = false
    check(after.failing.length === 0,
      `no failing eh_study response after recovery (${after.requests} eh_study request(s) seen, `
      + `${after.failing.length} with status ≥ 500${after.failing.length ? `: ${after.failing.join(', ')}` : ''})`)
    await shot(p2, 'p24-b4-after-retry')
  } finally {
    await ctx2.close()
  }
}

// ── the P25 path (spec §6, §8.4; plan P25 row 5) ────────────────────────────
async function phaseP25(browser) {
  const consoleLines = []
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()
  page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
  page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
  const byId = id => page.locator(`[data-testid="${id}"]`)
  const textOf = async id => ((await byId(id).textContent()) ?? '').trim()
  // Every chat request body the page sends, in order.
  const streams = []
  page.on('request', r => {
    if (r.method() === 'POST' && r.url().endsWith('/api/chat/stream')) {
      try { streams.push(JSON.parse(r.postData() ?? '{}')) } catch { streams.push({}) }
    }
  })
  const userMessages = () => page.$$eval('[data-testid="chat-message"][data-role="user"]',
    els => els.map(e => (e.textContent ?? '').trim()))
  const waitUserMessage = (w, timeout = 30_000) => page.waitForFunction(x =>
    [...document.querySelectorAll('[data-testid="chat-message"][data-role="user"]')]
      .some(m => (m.textContent ?? '').includes(x)), w, { timeout })
  const waitIdle = (timeout = 60_000) => page.waitForFunction(() =>
    !document.querySelector('[data-testid="chat-abort"]'), null, { timeout })
  const lastStubText = async () => {
    const rec = await stubRequests()
    return rec.slice(stubSeenBase).at(-1)?.last_user_text ?? ''
  }
  const REPLY_DELAY_MS = 4000

  try {
    step(`stub model profile, replies after ${REPLY_DELAY_MS} ms (so a turn is visibly streaming)`)
    await activateStubProfile({ replyDelayMs: REPLY_DELAY_MS })

    step('fresh profile → Guided; data center template → hub design')
    await page.goto(`${WEB}/projects`, { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: /From template/ }).first().waitFor({ timeout: 30_000 })
    check(await page.evaluate(k => localStorage.getItem(k), MODE_KEY) === 'guided', 'first-time user is Guided')
    await page.getByRole('button', { name: /From template/ }).first().click()
    await byId('new-project-wizard').waitFor({ state: 'visible', timeout: 15_000 })
    await page.getByRole('button', { name: new RegExp(TEMPLATE_NAMES.eh_datacenter) }).click()
    await page.waitForURL(/\/app\?project=/, { timeout: 60_000 })
    await byId('hub-card-site').waitFor({ state: 'visible', timeout: 60_000 })
    const tagsBefore = { buses: await api('GET', '/api/network/buses'), links: await api('GET', '/api/network/links') }

    step('Goal → Run → done → Results')
    await byId('hub-rail-step-goal').click()
    await page.waitForFunction(() =>
      document.querySelector('[data-testid="hub-goal-lole"]')?.value === '3', null, { timeout: 30_000 })
    await page.waitForFunction(() => !document.querySelector('[data-testid="hub-goal-run"]')?.disabled,
      null, { timeout: 30_000 })
    const before = await snapshotTables()
    await byId('hub-goal-run').click()
    await byId('hub-goal-running').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('hub-card-results').waitFor({ state: 'visible', timeout: 10 * 60_000 })
    const study = await api('GET', '/api/results/eh_study')
    check(study?.status === 'done', 'study done')
    const diffs = tableDiffs(before, await snapshotTables())
    check(diffs.diffs.length === 0, `buses/links/generators equal after the study (*_nom_opt changes: ${diffs.nomOpt})`)
    const review = await api('GET', '/api/results/eh_review')

    step('Improve → "Let the assistant do this" (double click) → ONE user message, Guided context, no attachments')
    await byId('hub-rail-step-improve').click()
    await byId('hub-improve-list').waitFor({ state: 'visible', timeout: 15_000 })
    const f = review.findings.find(x => (x.severity === 'high' || x.severity === 'medium') && x.actions?.length)
    check(!!f, `a high/medium finding with an action: ${f?.id} → ${f?.actions?.[0]?.tool}`)
    const a = f.actions[0]
    const doText = `Apply this recommendation from the study review: "${f.title}". Run the tool ${a.tool} with exactly these arguments: ${JSON.stringify(a.args)}. Say in one sentence what will change, then proceed to the confirmation.`
    check((await byId(`hub-improve-do-${f.id}`).getAttribute('title')).startsWith('Sends this request to the assistant — your attached files are not included.'),
      'the button title says it sends, without attachments')
    const n0 = streams.length
    await byId(`hub-improve-do-${f.id}`).click()
    await byId(`hub-improve-do-${f.id}`).click()          // a double click is deduped
    await waitUserMessage(`Run the tool ${a.tool} with exactly these arguments`)
    await byId('chat-abort').waitFor({ state: 'visible', timeout: 5_000 })
    ok('the request is in the transcript as the user\'s message and the turn is streaming')
    // P25 gate B2: the bubble shows the plain label; the sent text is in a
    // collapsed Details; nothing scrolls sideways.
    const bubble = page.locator('[data-testid="chat-message"][data-role="user"]').last()
    const labelText = ((await bubble.locator('[data-testid="chat-message-label"]').textContent()) ?? '').trim()
    check(labelText.startsWith('Apply this recommendation: ') && !labelText.includes('Run the tool'),
      `bubble label: "${labelText}"`)
    check(await bubble.locator('details[data-testid="chat-message-details"]').evaluate(d => !d.open),
      'the sent text is in a collapsed Details')
    const overflow = await byId('chat-messages').evaluate(e => [e.scrollWidth, e.clientWidth])
    check(overflow[0] <= overflow[1], `transcript does not scroll sideways (scrollWidth ${overflow[0]} ≤ clientWidth ${overflow[1]})`)
    await shot(page, 'p25-improve-do-sent-streaming')

    step('a second card click while the turn streams is queued, not sent')
    await byId('hub-delegate-improve').click()
    const footerText = 'Apply the highest-severity recommendation from review_eh_study, one confirmation at a time, then review again.'
    await sleep(500)
    check(streams.length === n0 + 1, `one stream request so far (${streams.length - n0}); the double click was deduped`)
    check(!(await userMessages()).some(m => m.includes(footerText)), 'the second request is not in the transcript yet')
    const sent = streams[n0]
    check(sent.message === doText, 'stream body message === the §5.7 text')
    check(sent.attachment_file_ids === undefined, 'no attachment_file_ids')
    check(sent.ui_context?.ui_mode === 'guided' && sent.ui_context?.guided_step === 'improve'
      && sent.ui_context?.panel === 'hubDesign',
      `ui_context: ${JSON.stringify(sent.ui_context)}`)
    check(sent.input_mode === 'text', 'input_mode text')
    await shot(page, 'p25-second-click-queued')

    step('the stub\'s scripted tool call (§6.6) → confirmation card; the stub saw the Guided addendum')
    await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
    const card = await textOf('chat-confirmation-card')
    check(card.includes(a.tool), `confirmation card for ${a.tool}`)
    const recorded = await lastStubText()
    check(recorded.includes('Guided mode is on') && recorded.includes('"Improve" card'),
      'stub\'s recorded last user text contains "Guided mode is on" and the Improve card')
    check(recorded.trimEnd().endsWith(doText), 'the user\'s own words come last')
    check(streams.length === n0 + 1, 'the queued request still waits while the card is pending')
    await shot(page, 'p25-confirmation-card')

    step('decline → the turn ends → the queued request is sent')
    const beforeDecline = await snapshotTables()
    await byId('chat-confirm-deny').click()
    await byId('chat-confirmation-card').waitFor({ state: 'detached', timeout: 30_000 })
    await waitUserMessage(footerText, 60_000)
    check(streams.length === n0 + 2 && streams[n0 + 1].message === footerText,
      'the queued request was sent after the first turn ended, in order')
    await waitIdle()
    const declined = tableDiffs(beforeDecline, await snapshotTables())
    check(declined.diffs.length === 0, 'nothing changed on the network after the decline')
    const all = await userMessages()
    check(all.filter(m => m.includes(`Run the tool ${a.tool}`)).length === 1, 'the action request appears exactly once')
    await shot(page, 'p25-queued-sent-after-decline')

    step('Expert: a typed message carries no ui_mode and the stub sees no addendum')
    await byId('ui-mode-expert').click()
    await page.waitForFunction(() =>
      document.querySelector('[data-testid="ui-mode-expert"]')?.getAttribute('aria-pressed') === 'true',
    null, { timeout: 15_000 })
    // The switch's toast sits over the Send button until it fades.
    await page.getByText('Expert mode on').waitFor({ state: 'detached', timeout: 15_000 }).catch(() => {})
    const n2 = streams.length
    await byId('chat-input').fill('What does the study say?')
    await byId('chat-send').click()
    await waitUserMessage('What does the study say?')
    await waitIdle()
    const expertBody = streams[n2]
    check(!!expertBody && !('ui_mode' in (expertBody.ui_context ?? {}))
      && !('guided_step' in (expertBody.ui_context ?? {})),
      `Expert body has no ui_mode / guided_step (ui_context: ${JSON.stringify(expertBody?.ui_context ?? null)})`)
    const expertText = await lastStubText()
    check(expertText.includes('What does the study say?') && !expertText.includes('Guided mode is on')
      && !expertText.includes('mode: guided'), 'stub\'s recorded text has no Guided addendum')
    await shot(page, 'p25-expert-no-addendum')

    step('suggest_eh_setup on the template with its tags stripped: recovers them, writes nothing')
    const want = {
      import: tagsBefore.links.filter(l => l.eh_role === 'grid_import').map(l => l.name),
      poc: tagsBefore.buses.filter(b => b.eh_poc === true).map(b => b.name),
      critical: tagsBefore.buses.filter(b => b.eh_critical === true).map(b => b.name),
    }
    check(want.import.length && want.poc.length && want.critical.length,
      `template tags: ${JSON.stringify(want)}`)
    await api('PATCH', '/api/network/_bulk', { component_class: 'Bus',
      names: tagsBefore.buses.map(b => b.name), updates: { eh_poc: false, eh_critical: false } })
    await api('PATCH', '/api/network/_bulk', { component_class: 'Link',
      names: tagsBefore.links.map(l => l.name), updates: { eh_role: '' } })
    const stripped = await snapshotTables()
    check(!stripped.buses.some(b => b.eh_poc || b.eh_critical) && !stripped.links.some(l => l.eh_role),
      'tags stripped')
    const n3 = (await stubRequests()).length
    await byId('chat-input').fill('Run the tool suggest_eh_setup with exactly these arguments: {"archetype":"weak_flexible"}')
    await byId('chat-send').click()
    await page.waitForFunction(() => [...document.querySelectorAll('[data-testid="chat-message"]')]
      .some(m => (m.textContent ?? '').includes('Done — suggest_eh_setup finished.')), null, { timeout: 60_000 })
    await waitIdle()
    check((await byId('chat-confirmation-card').count()) === 0, 'a read tool: no confirmation card')
    const rec = (await stubRequests()).slice(n3)
    const toolMsg = rec.flatMap(r => r.payload.messages ?? []).filter(m => m.role === 'tool').at(-1)
    const body = String(toolMsg?.content ?? '')
    const jsonStart = body.indexOf('{')
    const result = JSON.parse(body.slice(jsonStart, body.lastIndexOf('}') + 1))
    const got = kind => result.suggestions.filter(s => s.kind === kind).map(s => s.name).sort()
    check(JSON.stringify(got('import_link')) === JSON.stringify([...want.import].sort()), `import link: ${got('import_link')}`)
    check(JSON.stringify(got('poc_bus')) === JSON.stringify([...want.poc].sort()), `PoC bus: ${got('poc_bus')}`)
    check(JSON.stringify(got('critical_bus')) === JSON.stringify([...want.critical].sort()), `critical: ${got('critical_bus')}`)
    info(`actions: ${result.actions.map(x => `${x.tool}(${x.args.name ?? x.args.names})`).join(', ')}`)
    const afterSuggest = tableDiffs(stripped, await snapshotTables())
    check(afterSuggest.diffs.length === 0, 'suggest_eh_setup wrote nothing (tables equal)')
    await shot(page, 'p25-suggest-eh-setup')

    step('B2: the Details expand to the exact text that was sent')
    const improveBubble = page.locator('[data-testid="chat-message"][data-role="user"]')
      .filter({ has: page.locator('[data-testid="chat-message-label"]') }).first()
    await improveBubble.scrollIntoViewIfNeeded()
    await improveBubble.locator('summary').click()
    const sentText = ((await improveBubble.locator('[data-testid="chat-message-text"]').textContent()) ?? '').trim()
    check(sentText === doText, 'expanded Details show the sent §5.7 text verbatim')
    const ow = await byId('chat-messages').evaluate(e => [e.scrollWidth, e.clientWidth])
    check(ow[0] <= ow[1], `expanded: still no sideways scroll (${ow[0]} ≤ ${ow[1]})`)
    await shot(page, 'p25-bubble-details-expanded')

    step('B1: a Site fix in Guided (update_component, write tier) stops at a confirmation card')
    await byId('ui-mode-guided').click()
    await page.waitForFunction(() =>
      document.querySelector('[data-testid="ui-mode-guided"]')?.getAttribute('aria-pressed') === 'true',
    null, { timeout: 15_000 })
    await page.getByText('Guided mode on').waitFor({ state: 'detached', timeout: 15_000 }).catch(() => {})
    if (!(await byId('hub-design-panel').isVisible().catch(() => false))) await byId('sidebar-hub-design').click()
    await byId('hub-rail-step-site').click()
    // (readiness still finds the grid link through its own selection rule
    // once the tags are gone, so the critical-load fix is the one offered)
    await byId('hub-site-fix-critical').waitFor({ state: 'visible', timeout: 60_000 })
    const beforeFix = await snapshotTables()
    const n4 = streams.length
    await byId('hub-site-fix-critical').click()
    await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
    check(await byId('chat-confirmation-card').getAttribute('data-tool-name') === 'update_component'
      && await byId('chat-confirmation-card').getAttribute('data-safety-tier') === 'write',
      'card for update_component, tier write')
    check(streams[n4]?.ui_context?.ui_mode === 'guided' && streams[n4]?.ui_context?.guided_step === 'site',
      'sent from the Site card in Guided')
    const whilePending = tableDiffs(beforeFix, await snapshotTables())
    check(whilePending.diffs.length === 0, 'nothing changed while the card waits')
    await byId('chat-confirmation-card').scrollIntoViewIfNeeded()
    await shot(page, 'p25-site-fix-card-guided')
    await byId('chat-confirm-deny').click()
    await byId('chat-confirmation-card').waitFor({ state: 'detached', timeout: 30_000 })
    await page.waitForFunction(() => [...document.querySelectorAll('[data-testid="chat-message"]')]
      .some(m => (m.textContent ?? '').includes('Understood — update_component was not applied.')), null, { timeout: 60_000 })
    await waitIdle()
    const afterDeny = tableDiffs(beforeFix, await snapshotTables())
    check(afterDeny.diffs.length === 0, 'denied: nothing changed')

    step('R1: several writes in ONE response — deny card 1, card 2 is still shown (5 rounds + 1 approve round)')
    // The Site footer asks to fix every gap; the stub (branch 4) reads
    // suggest_eh_setup and returns ALL its actions in one response, so the
    // backend cards them one after the other and the next card's frame can
    // land before the previous /confirm returns (re-gate R1).
    const cardArgs = async () => ((await byId('chat-confirmation-card').locator('pre').textContent()) ?? '').trim()
    const nextCard = prev => page.waitForFunction(p => {
      const c = document.querySelector('[data-testid="chat-confirmation-card"]')
      return c && (c.querySelector('pre')?.textContent ?? '').trim() !== p
    }, prev, { timeout: 8_000 })
    const beforeR1 = await snapshotTables()
    const answer = async (decision) => {
      const b = byId(decision === 'approve' ? 'chat-confirm-approve' : 'chat-confirm-deny')
      await b.click()
    }
    for (let round = 1; round <= 6; round++) {
      const approveFirst = round === 6
      await byId('hub-delegate-site').click()
      await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
      const seen = []
      let args = await cardArgs()
      seen.push(args)
      for (let k = 0; k < 10; k++) {
        await answer(approveFirst && k === 0 ? 'approve' : 'deny')
        const more = await nextCard(args).then(() => true, () => false)
        if (!more) break
        // The bug wiped the next card a moment after it rendered: look again.
        await sleep(600)
        check(await byId('chat-confirmation-card').isVisible(),
          `round ${round}: card ${seen.length + 1} still shown after answering card ${seen.length}`)
        args = await cardArgs()
        seen.push(args)
        if (round === 1 && k === 0) {
          await byId('chat-confirmation-card').scrollIntoViewIfNeeded()
          await shot(page, 'p25-r1-card2-after-deny')
        }
      }
      await waitIdle()
      check(seen.length >= 2, `round ${round}: ${seen.length} cards in one response, each shown after the previous answer (${approveFirst ? 'approve' : 'deny'} first)`)
      check((await byId('chat-confirmation-card').count()) === 0, `round ${round}: no card left, turn ended`)
      if (!approveFirst) {
        const d = tableDiffs(beforeR1, await snapshotTables())
        check(d.diffs.length === 0, `round ${round}: all denied → nothing changed`)
      }
    }

    step('note 3: the Goal VOLL button → update_solver_config card; VOLL unchanged until Approve')
    await api('PUT', '/api/simulation/solver_config', { voll: 0 })
    await byId('hub-rail-step-goal').click()
    await byId('hub-goal-voll-fix').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('hub-goal-voll-fix').click()
    await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
    check(await byId('chat-confirmation-card').getAttribute('data-tool-name') === 'update_solver_config',
      'card for update_solver_config (from the Goal button itself)')
    check((await textOf('chat-confirmation-header')) === 'Confirm this change', 'Guided header: "Confirm this change"')
    check((await api('GET', '/api/simulation/solver_config')).voll === 0, 'VOLL still 0 while the card waits')
    await byId('chat-confirmation-card').scrollIntoViewIfNeeded()
    await shot(page, 'p25-goal-voll-card')
    await byId('chat-confirm-approve').click()
    await waitIdle()
    check((await api('GET', '/api/simulation/solver_config')).voll === 5000, 'approved → VOLL 5000')
    await page.waitForFunction(() => /€5,000 per MWh/.test(
      document.querySelector('[data-testid="hub-goal-voll"]')?.textContent ?? ''), null, { timeout: 30_000 })
    ok('the Goal card shows €5,000 per MWh')

    step('note 3: Improve "Add a stress scenario" → read, then a put_stress_scenarios card; registry unchanged until Approve')
    const proj = encodeURIComponent(TEMPLATE_NAMES.eh_datacenter)
    const regBefore = (await api('GET', `/api/projects/${proj}/stress_scenarios`)).scenarios
    await byId('hub-rail-step-improve').click()
    await byId('hub-improve-add-stress').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('hub-improve-add-stress').click()
    await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
    check(await byId('chat-confirmation-card').getAttribute('data-tool-name') === 'put_stress_scenarios',
      'card for put_stress_scenarios (from the Improve button itself)')
    const regPending = (await api('GET', `/api/projects/${proj}/stress_scenarios`)).scenarios
    check(JSON.stringify(regPending) === JSON.stringify(regBefore), 'registry unchanged while the card waits')
    await byId('chat-confirmation-card').scrollIntoViewIfNeeded()
    await shot(page, 'p25-stress-card')
    await byId('chat-confirm-approve').click()
    await waitIdle()
    const regAfter = (await api('GET', `/api/projects/${proj}/stress_scenarios`)).scenarios
    check(regAfter.length === regBefore.length + 1
      && JSON.stringify(regAfter.slice(0, regBefore.length)) === JSON.stringify(regBefore),
      `approved → the whole list kept plus one (${regBefore.length} → ${regAfter.length})`)

    step('B1: the same Site fix in Expert applies directly (no card), as before P25')
    await byId('ui-mode-expert').click()
    await page.waitForFunction(() =>
      document.querySelector('[data-testid="ui-mode-expert"]')?.getAttribute('aria-pressed') === 'true',
    null, { timeout: 15_000 })
    await page.getByText('Expert mode on').waitFor({ state: 'detached', timeout: 15_000 }).catch(() => {})
    const siteFix = 'On the Site card, no critical load is tagged. Propose which buses must stay on (eh_critical = true) and tag them after I confirm.'
    await byId('chat-input').fill(siteFix)
    await byId('chat-send').click()
    await page.waitForFunction(() => [...document.querySelectorAll('[data-testid="chat-message"]')]
      .some(m => (m.textContent ?? '').includes('Done — update_component applied.')), null, { timeout: 60_000 })
    await waitIdle()
    check((await byId('chat-confirmation-card').count()) === 0, 'Expert: no confirmation card for the write')
    const buses = await api('GET', '/api/network/buses')
    check(buses.find(b => b.name === want.critical[0])?.eh_critical === true,
      `Expert: ${want.critical[0]} tagged eh_critical directly`)
    await shot(page, 'p25-site-fix-expert-direct')
  } catch (e) {
    try { await shot(page, 'FAILURE') } catch { /* page gone */ }
    const logFile = path.join(args.out, 'FAILURE-console.log')
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  } finally {
    await context.close()
  }
}

// ── the P26 path (spec §7 item 1; plan P26) ────────────────────────────────
// Per template, a fresh first-time browser context walks the whole Guided
// flow. Verdicts are recorded as observed, never forced: the headline is
// checked against §5.5 for whatever verdict the review reports.
const P26_TEMPLATES = [
  { id: 'eh_datacenter', label: 'dc', archetype: 'weak_flexible', lole: '3', expected: 'fail', improveDo: true, fmeaRows: 8 },
  { id: 'eh_h2_hub', label: 'h2', archetype: 'strong_grid', lole: '', expected: 'no target', improveDo: false, fmeaRows: 4 },
  { id: 'eh_microgrid', label: 'mg', archetype: 'off_grid', lole: '3', expected: 'inconclusive', improveDo: false, fmeaRows: 6 },
]
// Every Results tab that is not multi-period only (Results.tsx TABS).
const EXPERT_TABS = ['capex', 'dispatch', 'loadflow', 'prices', 'economics', 'emissions', 'curtailment',
  'lostload', 'adequacy', 'storage', 'fmea', 'asset']
// The Guided card's words for a write-tier tool (ChatPanel guidedConfirmWording).
function guidedHeaderFor(tool, tier) {
  if (tier !== 'write') return 'Confirm'
  if (/^export_|_export_/.test(tool)) return 'Confirm: export a file'
  if (tool === 'create_project_snapshot') return 'Confirm: save a copy'
  if (tool === 'load_project' || tool === 'activate_project') return 'Confirm: open a project'
  return 'Confirm this change'
}

async function phaseP26(browser) {
  const results = []
  step('stub model profile (every phase)')
  await activateStubProfile()
  for (const tpl of P26_TEMPLATES) results.push(await p26Template(browser, tpl))
  console.log('\nP26 walkthrough summary')
  for (const r of results) {
    console.log(`  ${r.id}: verdict=${r.verdict ?? 'none'} (P20 expected: ${r.expected})`)
    console.log(`      headline: ${r.headline}`)
    console.log(`      findings: ${r.findings}; FMEA rows: ${r.fmeaRows}; *_nom_opt changes: study ${r.nomOptStudy}, sweep ${r.nomOptSweep}`)
  }
  fs.writeFileSync(path.join(args.out, 'p26-verdicts.json'), JSON.stringify(results, null, 2))
  info(`verdicts ${path.join(args.out, 'p26-verdicts.json')}`)
  return results
}

async function p26Template(browser, tpl) {
  const consoleLines = []
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  if (args.phase === 'P31') await context.addInitScript(P31_TOAST_SAMPLER)
  const page = await context.newPage()
  page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
  page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
  const byId = id => page.locator(`[data-testid="${id}"]`)
  const railState = async s => byId(`hub-rail-step-${s}`).getAttribute('data-state')
  const textOf = async id => ((await byId(id).textContent()) ?? '').trim()
  const pressed = async m => (await byId(`ui-mode-${m}`).getAttribute('aria-pressed')) === 'true'
  const stored = () => page.evaluate(([m, e]) => ({
    mode: localStorage.getItem(m), explicit: localStorage.getItem(e),
  }), [MODE_KEY, EXPLICIT_KEY])
  const resultsTabIds = () => page.evaluate(() =>
    [...document.querySelectorAll('[data-testid^="results-tab-"]')]
      .map(el => el.getAttribute('data-testid').slice('results-tab-'.length)))
  const L = tpl.label
  const out = { id: tpl.id, expected: tpl.expected }
  try {
    // 1. first-time user → Guided before any project
    step(`[${tpl.id}] fresh first-time context → localStorage says guided`)
    await page.goto(`${WEB}/projects`, { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: /From template/ }).first().waitFor({ timeout: 30_000 })
    const s0 = await stored()
    check(s0.mode === 'guided' && s0.explicit === null, `stored ui-mode=${s0.mode}, explicit=${s0.explicit}`)
    await shot(page, `p26-${L}-01-first-time-projects`)

    // 2–3. template → workbench, switch guided, hub panel at Site
    step(`[${tpl.id}] New project → template → workbench, switch Guided, hub design at Site`)
    await page.getByRole('button', { name: /From template/ }).first().click()
    await byId('new-project-wizard').waitFor({ state: 'visible', timeout: 15_000 })
    await page.getByRole('button', { name: new RegExp(TEMPLATE_NAMES[tpl.id]) }).click()
    await page.waitForURL(/\/app\?project=/, { timeout: 60_000 })
    out.project = new URL(page.url()).searchParams.get('project')
    if (args.phase === 'P31') out.p31Toast = await p31ToastCheck(page, L)
    await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 30_000 })
    check(await pressed('guided') && !(await pressed('expert')), 'ui-mode-switch: guided pressed')
    await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('hub-card-site').waitFor({ state: 'visible', timeout: 60_000 })
    check(await railState('site') === 'current', 'rail at Site')
    // P26 item 8: the stub profile is active and ready → no Anthropic key offer.
    await byId('chat-launch-greeting').waitFor({ state: 'visible', timeout: 30_000 })
    await sleep(1000)
    check((await byId('chat-launch-key-offer').count()) === 0, 'greeting: no "Add an Anthropic API key" while the profile is ready')
    await shot(page, `p26-${L}-02-workbench-site`)

    // 4. Site rows
    step(`[${tpl.id}] Site rows: grid link, critical bus, strength, outage count`)
    await checkSiteRows(page, tpl.id, tpl.archetype)
    await shot(page, `p26-${L}-03-site`)

    // 5. Goal → Run → running → done → Results
    step(`[${tpl.id}] "Next: Goal" → Goal shows the default → Run → running → done → rail at Results`)
    await byId('hub-next-site').click()
    await byId('hub-goal-lole').waitFor({ state: 'visible', timeout: 15_000 })
    await page.waitForFunction(v =>
      document.querySelector('[data-testid="hub-goal-lole"]')?.value === v, tpl.lole, { timeout: 30_000 })
    ok(`Goal shows the default "${tpl.lole}"`)
    await page.waitForFunction(() => !document.querySelector('[data-testid="hub-goal-run"]')?.disabled,
      null, { timeout: 30_000 })
    await shot(page, `p26-${L}-04-goal`)
    const before = await snapshotTables()
    await byId('hub-goal-run').click()
    await byId('hub-goal-running').waitFor({ state: 'visible', timeout: 30_000 })
    ok(`running: "${await textOf('hub-goal-running')}"`)
    await shot(page, `p26-${L}-05-running`)
    await byId('hub-card-results').waitFor({ state: 'visible', timeout: 10 * 60_000 })
    check(await railState('results') === 'current', 'done → rail at Results')
    const study = await api('GET', '/api/results/eh_study')
    check(study?.status === 'done', 'study done')
    const afterStudy = tableDiffs(before, await snapshotTables())
    check(afterStudy.diffs.length === 0,
      `buses/links/generators equal after the study (*_nom_opt changes: ${afterStudy.nomOpt})`)
    out.nomOptStudy = afterStudy.nomOpt

    // 6. headline per §5.5, verdict as observed
    step(`[${tpl.id}] headline matches §5.5 for the observed verdict`)
    const review = await api('GET', '/api/results/eh_review')
    const report = study.report ?? await api('GET', '/api/results/eh_reference_design')
    await byId('hub-results-verdict').waitFor({ state: 'visible', timeout: 30_000 })
    const got = await textOf('hub-results-verdict')
    out.verdict = review.summary?.verdict ?? null
    out.headline = got
    info(`observed verdict: ${out.verdict} (P20 expected: ${tpl.expected})`)
    check(got === expectedHeadline(review, report), `headline (§5.5): "${got}"`)
    if (tpl.lole === '') {
      // P26 gate friction 5: no goal → a "Set a goal" button on Results.
      check(await byId('hub-results-set-goal').isVisible(), 'no goal: "Set a goal" button on Results')
    } else {
      check((await byId('hub-results-set-goal').count()) === 0, 'goal set: no "Set a goal" button')
    }
    // P26 item 7: the greeting points to Hub design, never "Not solved yet."
    const HUB_LINE = 'The last study’s results are in Hub design.'
    await page.waitForFunction(w => document.querySelector('[data-testid="chat-launch-solve"]')?.textContent === w,
      HUB_LINE, { timeout: 15_000 })
    ok(`greeting after the study: "${HUB_LINE}"`)
    await shot(page, `p26-${L}-06-results`)

    // 7. Improve (+ the assistant's confirmation card on the data center)
    step(`[${tpl.id}] "Next: Improve"${tpl.improveDo ? ': ≥ 1 finding → "Let the assistant do this" → confirmation card → decline' : ''}`)
    await byId('hub-next-results').click()
    await byId('hub-card-improve').waitFor({ state: 'visible', timeout: 15_000 })
    check(await railState('improve') === 'current', 'rail at Improve')
    const hm = (review.findings ?? []).filter(f => f.severity === 'high' || f.severity === 'medium')
    const listed = await page.locator('[data-testid="hub-improve-list"] > li').count()
    out.findings = listed
    check(listed === hm.length, `${listed} findings listed (${hm.map(f => f.id).join(', ') || 'none'})`)
    if (tpl.improveDo) {
      check(listed >= 1, 'the data center lists at least one finding')
      const f = hm.find(x => x.actions?.length)
      check(!!f, `a finding with an action: ${f?.id} → ${f?.actions?.[0]?.tool}`)
      const beforeDo = await snapshotTables()
      const n0 = (await stubRequests()).length
      await byId(`hub-improve-do-${f.id}`).click()
      await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
      const tool = await byId('chat-confirmation-card').getAttribute('data-tool-name')
      const tier = await byId('chat-confirmation-card').getAttribute('data-safety-tier')
      check(tool === f.actions[0].tool, `confirmation card for ${tool} (tier ${tier})`)
      const header = await textOf('chat-confirmation-header')
      check(header === guidedHeaderFor(tool, tier), `card header in plain words: "${header}"`)
      const summary = await textOf('chat-confirmation-summary')
      const budget = f.actions[0].args?.budget_solves
      check(summary === (typeof budget === 'number'
        ? `Run the reliability study for this site (about ${budget} calculation steps)`
        : 'Run the reliability study for this site'), `card summary: "${summary}"`)
      check(!(await byId('chat-confirmation-details').evaluate(d => d.open)),
        'tool id and arguments in a collapsed Details')
      check(!(await byId('chat-confirmation-card').innerText()).includes('mc_certify'),
        'no engine ids visible on the card')
      out.card = { tool, tier, header, summary }
      const rec = await stubRequests()
      check(rec.length > n0 && rec.slice(n0).some(r => (r.last_user_text ?? '').includes('Guided mode is on')),
        'the stub saw "Guided mode is on"')
      await shot(page, `p26-${L}-07-improve-card`)
      await byId('chat-confirm-deny').click()
      await byId('chat-confirmation-card').waitFor({ state: 'detached', timeout: 30_000 })
      await page.waitForFunction(() => !document.querySelector('[data-testid="chat-abort"]'), null, { timeout: 60_000 })
      // P26 item 6: one plain line; the technical ones are under Details / hidden.
      // P29 (B1): every tool line now has a Guided label, so the declined
      // line is one of the labels, not necessarily the first.
      check((await byId('chat-tool-label').allTextContents()).includes('You declined. Nothing was changed.'),
        'transcript: "You declined. Nothing was changed."')
      const visible = await byId('chat-messages').innerText()
      check(!visible.includes('confirmation_denied') && !/^denied: /m.test(visible),
        'no confirmation_denied / "denied:" line visible')
      await shot(page, `p26-${L}-07b-declined`)
      const declined = tableDiffs(beforeDo, await snapshotTables())
      check(declined.diffs.length === 0 && declined.nomOpt === 0, 'declined: nothing changed')
      if (args.phase === 'P29') await p29Transcript(page, 'after the Improve "Let the assistant do this" step')

      // P26 gate B2: a destructive card names its target and opens its Details.
      step(`[${tpl.id}] a destructive card names what it deletes → decline`)
      await byId('chat-input').fill('Run the tool delete_component with exactly these arguments: {"component_class":"Generator","name":"genset_1"}')
      await byId('chat-send').click()
      await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
      check(await textOf('chat-confirmation-summary') === 'Delete genset_1 from the network',
        'destructive card: "Delete genset_1 from the network"')
      check(await byId('chat-confirmation-details').evaluate(d => d.open), 'destructive card: Details open')
      await shot(page, `p26-${L}-07c-delete-card`)
      const beforeDel = await snapshotTables()
      await byId('chat-confirm-deny').click()
      await byId('chat-confirmation-card').waitFor({ state: 'detached', timeout: 30_000 })
      await page.waitForFunction(() => !document.querySelector('[data-testid="chat-abort"]'), null, { timeout: 60_000 })
      check(tableDiffs(beforeDel, await snapshotTables()).diffs.length === 0, 'declined: genset_1 still there')

      // The P25-gate carry-over: a non-editing write says what it is for.
      step(`[${tpl.id}] an export asks "Confirm: export a file" and says the network is not changed → decline`)
      await byId('chat-input').fill('Run the tool export_to_csv with exactly these arguments: {"columns":["asset","risk"],"rows":[["genset_1","low"]],"filename":"p26_risks.csv"}')
      await byId('chat-send').click()
      await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
      check(await textOf('chat-confirmation-header') === 'Confirm: export a file', 'export card header "Confirm: export a file"')
      check(/network is not changed/.test(await textOf('chat-confirmation-note')), 'export card note: network not changed')
      await shot(page, `p26-${L}-08-export-card`)
      await byId('chat-confirm-deny').click()
      await byId('chat-confirmation-card').waitFor({ state: 'detached', timeout: 30_000 })
      await page.waitForFunction(() => !document.querySelector('[data-testid="chat-abort"]'), null, { timeout: 60_000 })
      if (args.phase === 'P29') await p29Transcript(page, 'after the delete and export turns')
    } else {
      info(`findings: ${hm.map(f => `${f.id}(${f.severity})`).join(', ') || 'none'}`)
      await shot(page, `p26-${L}-07-improve`)
    }

    // 8. Check risks (FMEA) → FMEA tab with rows
    step(`[${tpl.id}] "Check risks (FMEA)" → sweep → FMEA tab with rows; live tables equal`)
    const beforeSweep = await snapshotTables()
    await byId('hub-improve-fmea').click()
    await byId('hub-improve-fmea-started').waitFor({ state: 'visible', timeout: 30_000 })
    const until = Date.now() + 10 * 60_000
    let sweep = null
    await sleep(1000)
    while (Date.now() < until) {
      sweep = await api('GET', '/api/results/fmea_sweep')
      if (sweep && sweep.status !== 'running') break
      await sleep(1000)
    }
    check(sweep?.status === 'done', `sweep done (base_restored=${sweep?.base_restored})`)
    await byId('hub-improve-open-fmea').click()
    await byId('results-tab-fmea').waitFor({ state: 'visible', timeout: 30_000 })
    if (args.phase === 'P27b') {
      // P27b (c), spec §2.2: with the extra tick, ONE read after the modes
      // leave `running` + 2.5 s should already be the true count. Logged as
      // evidence for the gate; the settle loop below stays the assertion
      // until ten runs in a row agree.
      const u = Date.now() + 60_000
      while (Date.now() < u && (await api('GET', '/api/results/fmea_modes'))?.sweep_status === 'running') await sleep(500)
      await sleep(2500)
      const once = await page.locator('[data-testid="fmea-table"] tbody tr').count()
      out.fmeaOneShot = once
      info(`P27b (c) one-shot read after the extra tick: ${once} rows (expected ${tpl.fmeaRows})`)
    }
    // P26 gate note 1: right after the sweep the tab can show the partial
    // rows for ~2 s while its shared query catches up. Wait until "Sweeping…"
    // is gone and the row count has held for 3 s, then assert the true count.
    const rowCount = () => page.locator('[data-testid="fmea-table"] tbody tr').count()
    let last = -1, since = Date.now()
    const settleUntil = Date.now() + 60_000
    while (Date.now() < settleUntil) {
      // P29 (B2): the Guided button reads "Checking…" while the sweep runs.
      const sweeping = await page.getByText(/(Sweeping|Checking)…/).count()
      const n = await rowCount()
      if (n !== last || sweeping) { last = n; since = Date.now() }
      else if (n > 0 && Date.now() - since >= 3000) break
      await sleep(250)
    }
    out.fmeaRows = await rowCount()
    check(out.fmeaRows === tpl.fmeaRows, `FMEA rows settled at ${out.fmeaRows} (expected ${tpl.fmeaRows})`)
    check((await byId('results-tab-fmea').getAttribute('class')).includes('border-accent'), 'FMEA tab active')
    if (args.phase === 'P29' && tpl.id === 'eh_datacenter') out.p29 = await p29FmeaStep(page, L)
    const afterSweep = tableDiffs(beforeSweep, await snapshotTables())
    check(afterSweep.diffs.length === 0,
      `buses/links/generators equal after the sweep (*_nom_opt changes: ${afterSweep.nomOpt})`)
    out.nomOptSweep = afterSweep.nomOpt
    if (!tpl.improveDo) {
      // P26 item 7, after the sweep too (no chat yet, so the greeting shows).
      await byId('sidebar-hub-design').click()
      await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 15_000 })
      const line = await textOf('chat-launch-solve')
      check(line !== 'Not solved yet.' && /Hub design/.test(line), `greeting after the sweep: "${line}"`)
      await shot(page, `p26-${L}-08b-greeting-after-sweep`)
      await page.keyboard.press('Control+k')
      await page.getByPlaceholder(/Type a command/i).fill('Open results panel')
      await page.getByText('Open results panel', { exact: true }).first().click()
      await byId('results-tab-adequacy').waitFor({ state: 'visible', timeout: 30_000 })
    }
    const overall = tableDiffs(before, await snapshotTables())
    check(overall.diffs.length === 0, 'buses/links/generators equal to before the study (except *_nom_opt)')
    await shot(page, `p26-${L}-09-fmea-tab`)

    // 9. mode switching and persistence
    step(`[${tpl.id}] switch to Expert → every sidebar section and every Results tab back`)
    await byId('ui-mode-expert').click()
    await byId('sidebar-section-data').waitFor({ state: 'visible', timeout: 10_000 })
    for (const id of ['sidebar-section-project', 'sidebar-section-data', 'sidebar-section-simulation',
      'sidebar-mode-switcher']) check(await byId(id).isVisible(), `sidebar: ${id} visible`)
    check((await byId('sidebar-hub-design').count()) === 0, 'sidebar: no Hub design row')
    const tabs = await resultsTabIds()
    check(EXPERT_TABS.every(t => tabs.includes(t)), `results tabs (${tabs.length}): ${tabs.join(', ')}`)
    const s1 = await stored()
    check(s1.mode === 'expert' && s1.explicit === '1', `stored ui-mode=${s1.mode}, explicit=${s1.explicit}`)
    await shot(page, `p26-${L}-10-expert`)
    if (tpl.improveDo) {
      step(`[${tpl.id}] Expert: a typed message reaches the stub without the Guided addendum`)
      await page.getByText('Expert mode on').waitFor({ state: 'detached', timeout: 15_000 }).catch(() => {})
      const n1 = (await stubRequests()).length
      await byId('chat-input').fill('What does the study say?')
      await byId('chat-send').click()
      await page.waitForFunction(() => !document.querySelector('[data-testid="chat-abort"]'), null, { timeout: 60_000 })
      const rec = (await stubRequests()).slice(n1)
      const t = rec.at(-1)?.last_user_text ?? ''
      check(t.includes('What does the study say?') && !t.includes('Guided mode is on'), 'Expert: no addendum')
    }

    step(`[${tpl.id}] reload → Expert persists`)
    await page.reload({ waitUntil: 'domcontentloaded' })
    await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('sidebar-section-data').waitFor({ state: 'visible', timeout: 30_000 })
    check(await pressed('expert'), 'Expert after reload')
    await sleep(1000)
    check((await byId('hub-design-panel').count()) === 0, 'no hubDesign auto-open in Expert')
    await shot(page, `p26-${L}-11-expert-reloaded`)

    step(`[${tpl.id}] switch to Guided → reload → Guided persists`)
    await byId('ui-mode-guided').click()
    await byId('sidebar-hub-design').waitFor({ state: 'visible', timeout: 10_000 })
    const s2 = await stored()
    check(s2.mode === 'guided' && s2.explicit === '1', `stored ui-mode=${s2.mode}, explicit=${s2.explicit}`)
    await page.reload({ waitUntil: 'domcontentloaded' })
    await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 30_000 })
    await byId('sidebar-hub-design').waitFor({ state: 'visible', timeout: 30_000 })
    check(await pressed('guided'), 'Guided after reload')
    for (const id of ['sidebar-section-data', 'sidebar-section-simulation', 'sidebar-mode-switcher']) {
      check((await byId(id).count()) === 0, `sidebar: ${id} hidden again`)
    }
    await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 30_000 })
    ok('hub design reopens with the study done')
    await shot(page, `p26-${L}-12-guided-reloaded`)
    return out
  } catch (e) {
    try { await shot(page, `FAILURE-${L}`) } catch { /* page gone */ }
    const logFile = path.join(args.out, `FAILURE-${L}-console.log`)
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  } finally {
    await context.close()
  }
}

// ── the P27a extension (deferred spec 2026-09-28 §1.5) ─────────────────────
async function rawApi(method, route, body) {
  const r = await fetch(`${API}${route}`, {
    method,
    headers: body ? { 'content-type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  const text = await r.text()
  let json = null
  try { json = text ? JSON.parse(text) : null } catch { /* not JSON */ }
  return { status: r.status, json, text }
}

async function phaseP27a(browser) {
  const { project } = await phaseP229(browser)
  const consoleLines = []
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  await seedStorageOnce(context, {
    'network-diagram:ui-mode': 'expert',
    'network-diagram:ui-mode-explicit': '1',
  })
  const page = await context.newPage()
  page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
  page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
  const byId = id => page.locator(`[data-testid="${id}"]`)
  const resultsNav = () => page.getByRole('button', { name: 'Results', exact: true }).first()
  // Every toast text shown from now on (react-hot-toast renders role=status).
  await page.addInitScript(() => {
    window.__toasts = []
    new MutationObserver(() => {
      for (const el of document.querySelectorAll('[role="status"]')) {
        if (el.__seen) continue
        el.__seen = true
        window.__toasts.push((el.textContent ?? '').trim())
      }
    }).observe(document, { childList: true, subtree: true })
  })
  const toastsNow = () => page.evaluate(() => window.__toasts.slice())

  try {
    // ── (a) edit during a sweep ────────────────────────────────────────────
    step(`P27a (a): reopen ${project} (Expert) and put a bus in Edit on the Properties panel`)
    await page.goto(`${WEB}/app?project=${encodeURIComponent(project)}`, { waitUntil: 'domcontentloaded' })
    await resultsNav().waitFor({ timeout: 60_000 })
    const buses = await api('GET', '/api/network/buses')
    const bus = buses.find(b => b.eh_poc === true) ?? buses[0]
    const newControl = bus.control === 'PV' ? 'PQ' : 'PV'
    info(`bus ${bus.name}: control ${bus.control} → ${newControl}`)

    async function openBusEdit() {
      // Select the bus from the bottom Buses table (a row click selects it
      // and opens the Properties panel), then Edit Bus.
      // Click the bus on the canvas (a React Flow node) — the user's way to
      // put it on the Properties panel.
      for (let i = 0; i < 3; i++) {
        await page.locator('.react-flow__node', { hasText: bus.name })
          .first().click()
        try {
          await byId('props-edit-bus').waitFor({ state: 'visible', timeout: 10_000 })
          break
        } catch { info(`bus not on the Properties panel yet (click ${i + 1})`) }
      }
      await byId('props-edit-bus').waitFor({ state: 'visible', timeout: 10_000 })
      await ensureBusEdit()
      ok(`Bus ${bus.name} in Edit on the Properties panel`)
    }
    async function ensureBusEdit() {
      if (!(await byId('eh-bus-fields').isVisible().catch(() => false))) {
        await byId('props-edit-bus').click()
      }
      await byId('eh-bus-fields').waitFor({ state: 'visible', timeout: 10_000 })
    }
    async function saveBusEdit() {
      // The Bus card's EditShell (the box around the EH fields).
      const shell = byId('eh-bus-fields')
        .locator('xpath=ancestor::div[contains(@class, "border-accent/30")][1]')
      await shell.locator('select').filter({ has: page.locator('option[value="Slack"]') })
        .first().selectOption(newControl)
      await shell.getByRole('button', { name: 'Save', exact: true }).click()
    }

    let refused = false
    for (let attempt = 1; attempt <= 3 && !refused; attempt++) {
      await openBusEdit()
      step(`start a B/C sweep from the FMEA tab (attempt ${attempt})`)
      await resultsNav().click()
      await page.getByRole('button', { name: 'FMEA', exact: true }).click()
      await byId('fmea-sweep').click()
      let sw = null
      for (let i = 0; i < 50; i++) {
        sw = await api('GET', '/api/results/fmea_sweep')
        if (sw?.status === 'running') break
        await sleep(100)
      }
      check(sw?.status === 'running', 'fmea_sweep.status === running')
      const t0 = Date.now()
      const r = await rawApi('PUT', `/api/network/buses/${encodeURIComponent(bus.name)}`,
        { name: bus.name, control: newControl })
      info(`PUT during the sweep: ${r.status} ${r.text.slice(0, 200)}`)
      check(r.status === 409 && r.json?.detail?.error_kind === 'study_in_flight',
        `PUT /api/network/buses/${bus.name} → 409, detail.error_kind=${r.json?.detail?.error_kind}`)
      // The browser edit: leave Results (the bus stays selected on the
      // Properties panel), Edit Bus, then Save.
      await resultsNav().click()
      await ensureBusEdit()
      const n0 = (await toastsNow()).length
      const still = (await api('GET', '/api/results/fmea_sweep'))?.status === 'running'
      await saveBusEdit()
      await sleep(2500)
      const after = (await api('GET', '/api/results/fmea_sweep'))?.status
      info(`browser save sent ${((Date.now() - t0) / 1000).toFixed(1)} s after the PUT; sweep running before save=${still}, now=${after}`)
      if (!still) {
        info('the sweep finished before the browser save — waiting it out and retrying')
        const u = Date.now() + 10 * 60_000
        while (Date.now() < u && (await api('GET', '/api/results/fmea_sweep'))?.status === 'running') await sleep(1000)
        // undo whatever the late save did, so the next attempt starts equal
        await rawApi('PUT', `/api/network/buses/${encodeURIComponent(bus.name)}`,
          { name: bus.name, control: bus.control })
        await page.reload({ waitUntil: 'domcontentloaded' })
        await resultsNav().waitFor({ timeout: 60_000 })
        continue
      }
      const shown = (await toastsNow()).slice(n0)
      info(`toasts after the browser save: ${JSON.stringify(shown)}`)
      // ONE toast (no double toast: `study_in_flight` is already in the
      // client's QUIET_TOAST_CODES on master, so the interceptor stays quiet
      // and the Properties card's own onError is the one toast). Spec §1.5
      // wants its text to contain "is running": since P27b (A1-FE) the card
      // toasts `detail.message` through `blockerMessage`.
      check(shown.length === 1, `exactly one toast for the refused save: "${shown[0]}"`)
      // P27b (A1-FE): the card's toast carries the backend's sentence.
      check(shown[0].includes('is running'), 'the toast carries the backend sentence ("… is running …")')
      const row = (await api('GET', '/api/network/buses')).find(b => b.name === bus.name)
      // Mid-sweep the solve's topology pass shows its own `control` (P22.9
      // bug 3; put back when the sweep ends) — so "unchanged" here means the
      // user's value did not land; the full equality is checked after the sweep.
      check(row.control !== newControl, `the refused edit did not land (control reads ${row.control} mid-sweep)`)
      await shot(page, 'p27a-edit-refused-during-sweep')
      refused = true
    }
    check(refused, 'the browser save was sent while the sweep ran, and was refused')

    step('wait for the sweep; the same edit succeeds')
    const until = Date.now() + 10 * 60_000
    let sweep = null
    while (Date.now() < until) {
      sweep = await api('GET', '/api/results/fmea_sweep')
      if (sweep?.status !== 'running') break
      await sleep(1000)
    }
    check(sweep?.status === 'done', `sweep ${sweep?.status}`)
    const restored = (await api('GET', '/api/network/buses')).find(b => b.name === bus.name)
    check(JSON.stringify(restored) === JSON.stringify(bus),
      `bus ${bus.name} row unchanged after the sweep (control ${restored.control})`)
    if (await byId('props-edit-bus').isVisible().catch(() => false)
      || await byId('eh-bus-fields').isVisible().catch(() => false)) await ensureBusEdit()
    else await openBusEdit()
    const n1 = (await toastsNow()).length
    await saveBusEdit()
    await page.waitForFunction(() => window.__toasts.some(t => t.includes('Bus updated')),
      null, { timeout: 15_000 })
    const row2 = (await api('GET', '/api/network/buses')).find(b => b.name === bus.name)
    check(row2.control === newControl, `bus ${bus.name} control is now ${row2.control}`)
    info(`toasts: ${JSON.stringify((await toastsNow()).slice(n1))}`)
    await shot(page, 'p27a-edit-after-sweep')

    // ── (b) stub branch 7: template create + a second tool in one response ──
    step('P27a (b): stub branch 7 from the dock (Expert) — create from a template, then list buses')
    const newName = `p27a-${Date.now().toString(36)}`
    const input = byId('chat-input')
    await page.waitForSelector(
      '[data-testid="chat-input"]:visible, [data-testid="companion-compose"]:visible',
      { timeout: 30_000 })
    if (!(await input.isVisible().catch(() => false))) await byId('companion-compose').click()
    await input.waitFor({ state: 'visible', timeout: 15_000 })
    await input.fill(`Create a project from the ${args.template} template called ${newName}`)
    await byId('chat-send').click()
    await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
    const card = ((await byId('chat-confirmation-card').textContent()) ?? '')
    check(card.includes('create_project_from_template'), 'confirmation card for create_project_from_template')
    await byId('chat-confirm-approve').click()
    await page.waitForFunction(() => !document.querySelector('[data-testid="chat-abort"]'),
      null, { timeout: 120_000 })
    const toolLines = await page.$$eval('[data-testid="chat-message"]',
      els => els.map(e => (e.textContent ?? '').trim()))
    info(`transcript lines: ${JSON.stringify(toolLines.slice(-6))}`)
    await page.waitForFunction(n => window.__toasts.some(t => t.includes(`Active project: ${n}`)),
      newName, { timeout: 15_000 })
    ok(`toast "Active project: ${newName}"`)
    // The dock follows the rebind to the new project's own (empty) chat, so
    // the rebind is read from the toast above (spec: `ChatPanel.tsx` toast),
    // and what the tools returned from the stub's record below.
    const meta = await api('GET', '/api/network/meta')
    check(meta.loaded_project === newName, `GET /api/network/meta loaded_project=${meta.loaded_project}`)
    const rec = (await stubRequests()).slice(stubSeenBase)
    const lastMsgs = rec.at(-1)?.payload?.messages ?? []
    const r7b = lastMsgs.find(m => m.role === 'tool' && m.tool_call_id === 'call_stub_7b')
    const c7b = String(r7b?.content ?? '')
    info(`call_stub_7b result: ${c7b.slice(0, 160)}`)
    check(r7b && !c7b.includes('project_switched_mid_turn') && !c7b.startsWith('tool_error'),
      'the second tool in the same response (call_stub_7b list_components) returned a tool_result')
    const r7a = lastMsgs.find(m => m.role === 'tool' && m.tool_call_id === 'call_stub_7a')
    info(`call_stub_7a result: ${String(r7a?.content ?? '').slice(0, 160)}`)
    check(!lastMsgs.some(m => m.role === 'tool' && String(m.content ?? '').includes('project_switched_mid_turn')),
      'no tool of the turn was refused with project_switched_mid_turn')
    const nb = (await api('GET', '/api/network/buses')).length
    info(`buses on ${newName} (api): ${nb}`)
    await shot(page, 'p27a-branch7-transcript')

    step('manual save (Ctrl+S) → POST /api/projects/<name> 200, no 409 in the console')
    const c0 = consoleLines.length
    await page.locator('body').click({ position: { x: 5, y: 5 } }).catch(() => {})
    const saved = page.waitForResponse(r => r.request().method() === 'POST'
      && new URL(r.url()).pathname === `/api/projects/${newName}`, { timeout: 60_000 })
    await page.keyboard.press('Control+s')
    const resp = await saved
    check(resp.status() === 200, `POST /api/projects/${newName} → ${resp.status()}`)
    await sleep(1500)
    const later = consoleLines.slice(c0)
    check(!later.some(l => l.includes('409')), `no 409 in the console (${later.length} lines since)`)
    await shot(page, 'p27a-saved')
  } catch (e) {
    try { await shot(page, 'FAILURE-p27a') } catch { /* page gone */ }
    const logFile = path.join(args.out, 'FAILURE-p27a-console.log')
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  } finally {
    await context.close()
  }
}

// ── the P27b extension (deferred spec 2026-09-28 §2.5) ─────────────────────
const MISMATCH_SENTENCE = (tab, backend) =>
  `This tab shows ${tab}, but the app is now on ${backend}. Changes from this tab are paused.`
const STUDY_RUNNING_SWITCH =
  'A study is still running: wait for it to finish or abort it before switching project.'

async function phaseP27b(browser) {
  const { project: p229 } = await phaseP229(browser)
  // P26 creates every template under its default name again, so the P22.9
  // data-center project moves out of the way first (the route answers 409
  // "already exists" otherwise); it stays the tab's project below.
  const dc = 'P27b Data Center'
  await api('POST', `/api/projects/${encodeURIComponent(p229)}/rename`, { new_name: dc })
  ok(`P22.9 project renamed: ${p229} → ${dc}`)
  const p26 = await phaseP26(browser)
  const other = p26.find(r => r.id === 'eh_h2_hub')?.project
  check(Boolean(dc) && Boolean(other) && dc !== other, `tab project ${dc}, other project ${other}`)
  await p27bRestart(browser, dc, other)
  // (b) creates the H2 hub from its template: move P26's copy (same default
  // name) out of the way first, as for P22.9's data center above.
  await api('POST', `/api/projects/${encodeURIComponent(other)}/rename`, { new_name: `P26 ${other}` })
  ok(`P26 project renamed: ${other} → P26 ${other}`)
  await p27bMidStudySwitch(browser, dc)
  const oneShot = p26.map(r => `${r.id}: ${r.fmeaOneShot} (settled ${r.fmeaRows})`).join('; ')
  info(`P27b (c) FMEA one-shot reads after the extra tick — ${oneShot}`)
}

async function p27bRestart(browser, dc, other) {
  const consoleLines = []
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  await seedStorageOnce(context, {
    'network-diagram:ui-mode': 'expert',
    'network-diagram:ui-mode-explicit': '1',
    'network-diagram:autosave': 'true',
  })
  const page = await context.newPage()
  page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
  page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
  const writes = []
  page.on('request', r => {
    const u = new URL(r.url())
    if (u.pathname.startsWith('/api/') && r.method() !== 'GET') writes.push(`${r.method()} ${u.pathname}`)
  })
  const byId = id => page.locator(`[data-testid="${id}"]`)
  const resultsNav = () => page.getByRole('button', { name: 'Results', exact: true }).first()
  await page.addInitScript(() => {
    window.__toasts = []
    new MutationObserver(() => {
      for (const el of document.querySelectorAll('[role="status"]')) {
        if (el.__seen) continue
        el.__seen = true
        window.__toasts.push((el.textContent ?? '').trim())
      }
    }).observe(document, { childList: true, subtree: true })
  })

  async function openAnyBusEdit(names) {
    for (let i = 0; i < 3; i++) {
      for (const n of names) {
        const node = page.locator('.react-flow__node', { hasText: n }).first()
        if (!(await node.count())) continue
        await node.click().catch(() => {})
        try {
          await byId('props-edit-bus').waitFor({ state: 'visible', timeout: 5_000 })
          return n
        } catch { /* try the next one */ }
      }
    }
    throw new Error(`no bus of ${JSON.stringify(names.slice(0, 5))} could be opened on the Properties panel`)
  }
  async function saveBusControl(value) {
    if (!(await byId('eh-bus-fields').isVisible().catch(() => false))) await byId('props-edit-bus').click()
    await byId('eh-bus-fields').waitFor({ state: 'visible', timeout: 10_000 })
    const shell = byId('eh-bus-fields')
      .locator('xpath=ancestor::div[contains(@class, "border-accent/30")][1]')
    await shell.locator('select').filter({ has: page.locator('option[value="Slack"]') })
      .first().selectOption(value)
    await shell.getByRole('button', { name: 'Save', exact: true }).click()
  }

  try {
    step(`P27b (a): open ${dc} in an Expert tab (autosave on), then restart only the backend`)
    await page.goto(`${WEB}/app?project=${encodeURIComponent(dc)}`, { waitUntil: 'domcontentloaded' })
    await resultsNav().waitFor({ timeout: 60_000 })
    await page.waitForFunction(() => !new URL(location.href).searchParams.get('project'), null, { timeout: 30_000 })
    const m0 = await api('GET', '/api/network/meta')
    check(m0.loaded_project === dc, `before the restart meta.loaded_project=${m0.loaded_project}`)
    const dcBuses = (await api('GET', '/api/network/buses')).map(b => b.name)
    const pageUrl = page.url()

    await stop('uvicorn')
    startBackend()
    await waitFor(`${API}/api/health`, 'uvicorn (restarted)', 180_000)
    ok('uvicorn restarted on the same RUN dirs; /api/health 200')
    const after = await api('GET', '/api/network/meta')
    info(`after the restart the backend is bound to ${JSON.stringify(after.loaded_project)}`)
    await api('POST', `/api/projects/${encodeURIComponent(other)}/activate`)
    check((await api('GET', '/api/network/meta')).loaded_project === other,
      `POST /api/projects/${other}/activate → meta.loaded_project=${other}`)
    const tAct = Date.now()

    step('the tab (not reloaded) shows project-mismatch within 10 s, naming both projects')
    await byId('project-mismatch').waitFor({ state: 'visible', timeout: 10_000 })
    info(`banner after ${((Date.now() - tAct) / 1000).toFixed(1)} s`)
    check(page.url() === pageUrl, 'the page was not reloaded (same URL, same document)')
    const bannerText = (await byId('project-mismatch').textContent()) ?? ''
    check(bannerText.includes(MISMATCH_SENTENCE(dc, other)), `banner: "${MISMATCH_SENTENCE(dc, other)}"`)
    check((await byId('project-mismatch-reload').textContent()) === `Reload ${dc}`, `button "Reload ${dc}"`)
    check((await byId('project-mismatch-switch').textContent()) === `Switch to ${other}`, `button "Switch to ${other}"`)
    await shot(page, 'p27b-mismatch-banner')

    step('a Properties-panel bus edit sends no PUT; one project_mismatch refusal in the console')
    const otherBuses = (await api('GET', '/api/network/buses')).map(b => b.name)
    const bus = await openAnyBusEdit([...dcBuses, ...otherBuses])
    const w0 = writes.length
    const c0 = consoleLines.length
    await saveBusControl('PV')
    await sleep(2000)
    const sent = writes.slice(w0)
    check(!sent.some(w => w.startsWith('PUT /api/network/')), `no PUT left the tab (writes: ${JSON.stringify(sent)})`)
    const refusals = consoleLines.slice(c0).filter(l => l.includes('[project_mismatch]') && l.includes('/network/buses'))
    check(refusals.length === 1, `one project_mismatch refusal in the console: ${refusals[0]}`)
    await shot(page, 'p27b-edit-refused')

    step('no autosave POST /api/projects/<tab> for 10 s')
    const w1 = writes.length
    await sleep(10_000)
    // `writes` holds URL pathnames, so the name is percent-encoded there.
    const posts = writes.slice(w1).filter(w => w === `POST /api/projects/${encodeURIComponent(dc)}`)
    check(posts.length === 0, `autosave did not fire (${writes.slice(w1).length} writes in 10 s: ${JSON.stringify(writes.slice(w1))})`)

    step('Enter in the dock → chat-send-gate with the sentence, no /api/chat/stream')
    const input = byId('chat-input')
    await page.waitForSelector(
      '[data-testid="chat-input"]:visible, [data-testid="companion-compose"]:visible', { timeout: 30_000 })
    if (!(await input.isVisible().catch(() => false))) await byId('companion-compose').click()
    await input.waitFor({ state: 'visible', timeout: 15_000 })
    const w2 = writes.length
    await input.fill('Please change a bus')
    await input.press('Enter')
    await sleep(1500)
    check((await byId('chat-send-gate').textContent()) === MISMATCH_SENTENCE(dc, other), 'chat-send-gate shows the sentence')
    check(await byId('chat-send').isDisabled(), 'chat-send disabled')
    check(!writes.slice(w2).some(w => w.startsWith('POST /api/chat/stream')), 'no /api/chat/stream request left')
    await shot(page, 'p27b-chat-gated')

    step(`Reload ${dc} → the banner goes, meta.loaded_project=${dc}, the edit succeeds, Send enabled`)
    await byId('project-mismatch-reload').click()
    await byId('project-mismatch').waitFor({ state: 'detached', timeout: 60_000 })
    check((await api('GET', '/api/network/meta')).loaded_project === dc, `meta.loaded_project=${dc}`)
    const before = (await api('GET', '/api/network/buses')).find(b => b.name === bus)
    const target = before?.control === 'PV' ? 'PQ' : 'PV'
    if (!(await byId('props-edit-bus').isVisible().catch(() => false))
      && !(await byId('eh-bus-fields').isVisible().catch(() => false))) await openAnyBusEdit([bus])
    const put = page.waitForResponse(r => r.request().method() === 'PUT'
      && new URL(r.url()).pathname === `/api/network/buses/${encodeURIComponent(bus)}`, { timeout: 30_000 })
    await saveBusControl(target)
    check((await put).status() === 200, `PUT /api/network/buses/${bus} → 200`)
    await page.waitForFunction(() => window.__toasts.some(t => t.includes('Bus updated')), null, { timeout: 15_000 })
    const row = (await api('GET', '/api/network/buses')).find(b => b.name === bus)
    check(row.control === target, `bus ${bus} control is now ${row.control}`)
    await input.fill('hello again')
    check(!(await byId('chat-send').isDisabled()), 'chat-send enabled again')
    check((await byId('chat-send-gate').count()) === 0, 'no chat-send-gate')
    await input.fill('')
    await shot(page, 'p27b-reloaded')
  } catch (e) {
    try { await shot(page, 'FAILURE-p27b-restart') } catch { /* page gone */ }
    const logFile = path.join(args.out, 'FAILURE-p27b-restart-console.log')
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  } finally {
    await context.close()
  }
}

async function p27bMidStudySwitch(browser, dc) {
  const consoleLines = []
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  await seedStorageOnce(context, {
    'network-diagram:ui-mode': 'guided',
    'network-diagram:ui-mode-explicit': '1',
  })
  const page = await context.newPage()
  page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
  page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
  const byId = id => page.locator(`[data-testid="${id}"]`)
  try {
    step(`P27b (b): Guided, ${dc} — run a study, then try to switch template from the Start card`)
    await page.goto(`${WEB}/app?project=${encodeURIComponent(dc)}`, { waitUntil: 'domcontentloaded' })
    await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 60_000 })
    await page.waitForFunction(() => !new URL(location.href).searchParams.get('project'), null, { timeout: 30_000 })
    check((await api('GET', '/api/network/meta')).loaded_project === dc, `meta.loaded_project=${dc}`)
    const dcModes = new Set(((await api('GET', '/api/results/fmea_modes'))?.per_mode ?? []).map(r => r.name))
    await byId('hub-rail-step-goal').click()
    await byId('hub-goal-run').waitFor({ state: 'visible', timeout: 30_000 })
    await page.waitForFunction(() => !document.querySelector('[data-testid="hub-goal-run"]')?.disabled,
      null, { timeout: 60_000 })
    await byId('hub-goal-run').click()
    await byId('hub-goal-running').waitFor({ state: 'visible', timeout: 30_000 })
    check((await api('GET', '/api/results/eh_study'))?.status === 'running', 'eh_study running')
    await byId('hub-rail-step-start').click()
    const t2 = byId('hub-start-template-eh_h2_hub')
    await t2.waitFor({ state: 'visible', timeout: 15_000 })
    await page.waitForFunction(() => document.querySelector('[data-testid="hub-start-template-eh_h2_hub"]')?.disabled,
      null, { timeout: 15_000 })
    check(await t2.isDisabled(), 'template 2 disabled while the study runs')
    check((await t2.getAttribute('title')) === STUDY_RUNNING_SWITCH, `its line: "${STUDY_RUNNING_SWITCH}"`)
    await t2.click({ force: true }).catch(() => {})
    await sleep(1500)
    check((await api('GET', '/api/network/meta')).loaded_project === dc, 'no project change')
    await shot(page, 'p27b-switch-refused-mid-study')

    step('wait for the study; template 2 then opens project 2')
    const until = Date.now() + 10 * 60_000
    let st = null
    while (Date.now() < until) {
      st = await api('GET', '/api/results/eh_study')
      if (st?.status !== 'running') break
      await sleep(1000)
    }
    check(st?.status === 'done', `study ${st?.status}`)
    await page.waitForFunction(() => !document.querySelector('[data-testid="hub-start-template-eh_h2_hub"]')?.disabled,
      null, { timeout: 30_000 })
    await t2.click()
    let p2 = dc
    for (const u = Date.now() + 120_000; Date.now() < u && (p2 === dc || !p2); await sleep(1000)) {
      p2 = (await api('GET', '/api/network/meta')).loaded_project
    }
    check(Boolean(p2) && p2 !== dc, `the backend moved to project 2 (${p2})`)
    ok(`project 2: ${p2}`)
    await byId('hub-card-site').waitFor({ state: 'visible', timeout: 60_000 })
    await page.waitForSelector(
      '[data-testid="chat-launch-solve"]:visible, [data-testid="companion-compose"]:visible', { timeout: 30_000 })
    if (!(await byId('chat-launch-solve').isVisible().catch(() => false))) await byId('companion-compose').click()
    // P28 C6: a never-solved project's Guided greeting says where to start.
    await page.waitForFunction(w =>
      document.querySelector('[data-testid="chat-launch-solve"]')?.textContent === w,
    P28_C6, { timeout: 30_000 })
    ok(`greeting on project 2: "${P28_C6}" (P28 C6)`)
    check((await byId('hub-improve-list').count()) === 0, 'no hub-improve-list on project 2')
    const p2Modes = ((await api('GET', '/api/results/fmea_modes'))?.per_mode ?? [])
    const p2Names = p2Modes.map(r => r.name)
    check(p2Modes.every(r => r.failure_class !== 'B' && r.failure_class !== 'C'),
      `project 2's fmea_modes carry no sweep rows (${p2Modes.length} rows)`)
    check(dcModes.size > 0, `project 1 had ${dcModes.size} fmea_modes rows (so the next check means something)`)
    check(!(p2Names.length === dcModes.size && p2Names.every(n => dcModes.has(n))),
      `project 2's ${p2Names.length} rows are not project 1's ${dcModes.size} (${JSON.stringify(p2Names.slice(0, 6))})`)
    await shot(page, 'p27b-project-2')
  } catch (e) {
    try { await shot(page, 'FAILURE-p27b-switch') } catch { /* page gone */ }
    const logFile = path.join(args.out, 'FAILURE-p27b-switch-console.log')
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  } finally {
    await context.close()
  }
}

// ── the P32 extension (deferred spec 2026-09-28 §7.1) ──────────────────────
// Stub branch 7 from the dock: the assistant creates a project from a
// template. An implicit-Expert user starts Guided on the new project; an
// explicit-Expert user stays Expert.
async function p32Branch7(browser, { project, explicit }) {
  const label = explicit ? 'explicit' : 'implicit'
  const consoleLines = []
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const seed = {
    'network-diagram:current-project': project,
    [MODE_KEY]: 'expert',
  }
  if (explicit) seed[EXPLICIT_KEY] = '1'
  await seedStorageOnce(context, seed)
  const page = await context.newPage()
  page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
  page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
  const byId = id => page.locator(`[data-testid="${id}"]`)
  const pressed = async m => (await byId(`ui-mode-${m}`).getAttribute('aria-pressed')) === 'true'
  await page.addInitScript(() => {
    window.__toasts = []
    new MutationObserver(() => {
      for (const el of document.querySelectorAll('[role="status"]')) {
        if (el.__seen) continue
        el.__seen = true
        window.__toasts.push((el.textContent ?? '').trim())
      }
    }).observe(document, { childList: true, subtree: true })
  })
  try {
    step(`P32 (${label} Expert): open ${project}, then stub branch 7 from the dock`)
    // The backend is where the previous context's turn left it (the project
    // it created): bind it to the seeded project first, as a user's app would
    // be, so this tab starts matched (else the P27b fence rightly pauses it).
    await api('POST', `/api/projects/${encodeURIComponent(project)}/activate`)
    check((await api('GET', '/api/network/meta')).loaded_project === project,
      `POST /api/projects/${project}/activate → meta.loaded_project=${project}`)
    await page.goto(`${WEB}/app?project=${encodeURIComponent(project)}`, { waitUntil: 'domcontentloaded' })
    await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 60_000 })
    const stored = await page.evaluate(([m, e]) => ({ mode: localStorage.getItem(m), explicit: localStorage.getItem(e) }),
      [MODE_KEY, EXPLICIT_KEY])
    check(stored.mode === 'expert' && (stored.explicit === '1') === explicit,
      `stored mode expert, explicit=${stored.explicit}`)
    check(await pressed('expert'), 'ui-mode-expert is pressed before the turn')
    const newName = `p32-${label}-${Date.now().toString(36)}`
    const input = byId('chat-input')
    await page.waitForSelector(
      '[data-testid="chat-input"]:visible, [data-testid="companion-compose"]:visible',
      { timeout: 30_000 })
    if (!(await input.isVisible().catch(() => false))) await byId('companion-compose').click()
    await input.waitFor({ state: 'visible', timeout: 15_000 })
    await input.fill(`Create a project from the ${args.template} template called ${newName}`)
    await byId('chat-send').click()
    await byId('chat-confirmation-card').waitFor({ state: 'visible', timeout: 60_000 })
    const card = ((await byId('chat-confirmation-card').textContent()) ?? '')
    check(card.includes('create_project_from_template'), 'confirmation card for create_project_from_template')
    await byId('chat-confirm-approve').click()
    await page.waitForFunction(() => !document.querySelector('[data-testid="chat-abort"]'),
      null, { timeout: 120_000 })
    await page.waitForFunction(n => window.__toasts.some(t => t.includes(`Active project: ${n}`)),
      newName, { timeout: 15_000 })
    ok(`toast "Active project: ${newName}"`)
    const meta = await api('GET', '/api/network/meta')
    check(meta.loaded_project === newName, `GET /api/network/meta loaded_project=${meta.loaded_project}`)
    if (!explicit) {
      await page.waitForFunction(() =>
        document.querySelector('[data-testid="ui-mode-guided"]')?.getAttribute('aria-pressed') === 'true',
      null, { timeout: 15_000 })
      check(await pressed('guided') && !(await pressed('expert')), 'ui-mode-guided[aria-pressed="true"] after the turn')
      await byId('hub-card-site').waitFor({ state: 'visible', timeout: 30_000 })
      ok('hub-card-site visible (hub design opened for the new project)')
      check(await page.evaluate(k => localStorage.getItem(k), MODE_KEY) === 'guided', 'stored mode is guided')
      check(await page.evaluate(k => localStorage.getItem(k), EXPLICIT_KEY) === null, 'still no explicit flag')
    } else {
      await sleep(3000)
      check(await pressed('expert') && !(await pressed('guided')), 'ui-mode-expert still pressed after the turn')
      check((await byId('hub-card-site').count()) === 0, 'no hub-card-site')
    }
    check(await input.isVisible(), 'the assistant dock is still open')
    // The P27b detection needs two settled disagreeing samples (≥ 6 s at the
    // idle rate): watch past that window.
    await sleep(8000)
    check((await byId('project-mismatch').count()) === 0, 'no project-mismatch banner 8 s after the rebind')
    check(!consoleLines.some(l => l.includes('[project_mismatch]')), 'no project_mismatch refusal in the console')
    await shot(page, `p32-${label}-expert`)
    return newName
  } catch (e) {
    try { await shot(page, `FAILURE-p32-${label}`) } catch { /* page gone */ }
    const logFile = path.join(args.out, `FAILURE-p32-${label}-console.log`)
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  } finally {
    await context.close()
  }
}

async function phaseP32(browser) {
  await phaseP25(browser)
  const project = (await api('GET', '/api/network/meta')).loaded_project
  check(!!project, `the P25 project is loaded: ${project}`)
  await p32Branch7(browser, { project, explicit: false })
  await p32Branch7(browser, { project, explicit: true })
}


// ── the P28 extension (deferred spec 2026-09-28 §3.5) ──────────────────────
const STUB_PROFILE_2 = 'smoke-stub-2'
const ANTHROPIC_PROFILE = 'anthropic-sonnet'
const P28_STALE = 'A study has run, but the network was solved since — run it again in Hub design.'
const P28_DONE = 'The last study’s results are in Hub design.'
const P28_C6 = 'No study has run yet — start in Hub design.'
// P33b (spec 2026-10-06 §5): the two sentences of D-2.
const P33B_EDITED = 'The network has been edited since the last study — run it again in Hub design.'
const P33B_EDITED_CARD = 'The network has been edited since this study, so these results describe the design as it was. Run again to refresh.'

async function p28Context(browser, project, mode) {
  const consoleLines = []
  const streamBodies = []
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  await seedStorageOnce(context, {
    'network-diagram:current-project': project,
    [MODE_KEY]: mode,
    [EXPLICIT_KEY]: '1',
  })
  const page = await context.newPage()
  page.on('console', m => consoleLines.push(`[${m.type()}] ${m.text()}`))
  page.on('pageerror', e => consoleLines.push(`[pageerror] ${e.message}`))
  page.on('request', r => {
    if (r.url().includes('/api/chat/stream') && r.method() === 'POST') streamBodies.push(r.postData() ?? '')
  })
  const byId = id => page.locator(`[data-testid="${id}"]`)
  await api('POST', `/api/projects/${encodeURIComponent(project)}/activate`)
  await page.goto(`${WEB}/app?project=${encodeURIComponent(project)}`, { waitUntil: 'domcontentloaded' })
  await byId('ui-mode-switch').waitFor({ state: 'visible', timeout: 60_000 })
  async function openDock() {
    await page.waitForSelector(
      '[data-testid="chat-input"]:visible, [data-testid="companion-compose"]:visible',
      { timeout: 30_000 })
    if (!(await byId('chat-input').isVisible().catch(() => false))) await byId('companion-compose').click()
    await byId('chat-input').waitFor({ state: 'visible', timeout: 15_000 })
    await page.waitForSelector('[data-testid="chat-model-select"][data-profiles-state="ready"]', { timeout: 30_000 })
  }
  const sendDisabled = () => page.evaluate(() => document.querySelector('[data-testid="chat-send"]')?.disabled)
  async function fail(label, e) {
    try { await shot(page, `FAILURE-p28-${label}`) } catch { /* page gone */ }
    const logFile = path.join(args.out, `FAILURE-p28-${label}-console.log`)
    fs.writeFileSync(logFile, consoleLines.join('\n'))
    info(`console log ${logFile}`)
    throw e
  }
  return { context, page, byId, openDock, sendDisabled, streamBodies, fail }
}

// ── the P29 extension (deferred spec 2026-09-28 §4.5) ──────────────────────
// Base: P26. On the data-center run, after the Improve step the Guided
// transcript shows no raw progress line, and on the FMEA step the Guided tab
// reads in words, genset_1 says why it costs €0, and the exports are stable.

/** The text of every chat row outside its collapsed Details. */
async function p29Transcript(page, when) {
  step(`P29 (B1) the Guided transcript ${when}: no "→ " / "preparing" outside Details`)
  const rows = await page.evaluate(() =>
    [...document.querySelectorAll('[data-testid="chat-message"]')].map(r => {
      const c = r.cloneNode(true)
      c.querySelectorAll('details').forEach(d => d.remove())
      return { role: r.getAttribute('data-role'), text: (c.textContent ?? '').trim() }
    }))
  const labels = await page.locator('[data-testid="chat-tool-label"]').allTextContents()
  info(`transcript: ${rows.length} rows; tool labels: ${labels.map(l => `"${l}"`).join(', ') || 'none'}`)
  check(rows.some(r => r.role === 'tool'), 'the transcript has tool rows (the check is not vacuous)')
  const bad = rows.filter(r => /→ |preparing/.test(r.text))
  check(bad.length === 0, `no raw progress line visible${bad.length ? `: ${bad.map(b => JSON.stringify(b.text.slice(0, 80))).join('; ')}` : ''}`)
}

// The per_mode keys before P29 (copt_endpoint + the sweep rows); `zero_reason`
// is the one key P29 adds.
const P29_BASE_MODE_KEYS = new Set(['mode_id', 'component_class', 'name', 'failure_class',
  'occurrence_per_year', 'occurrence_basis', 'severity_eur', 'criticality_eur_per_year',
  'in_metric_scope', 'engine', 'fidelity', 'rate_source', 'library_citation', 'delta_eue_mwh', 'note'])
// C#14: the keys the ΔEUE basis adds to a row (the legacy one only on a
// sweep record saved before it).
const C14_DELTA_EUE_KEYS = new Set(['delta_eue_basis', 'full_outage_eue_mwh',
  'full_horizon_eue_mwh_legacy'])
const P29_REASONS = new Set(['no_shortfall', 'no_outage_data', 'unpriced', 'out_of_scope', null])
const P29_CSV_HEADER = 'mode_id,failure_class,component,name,occurrence_per_year,occurrence_basis,' +
  'severity_eur,criticality_eur_per_year,delta_eue_mwh,delta_eue_basis,in_metric_scope,mitigability,' +
  'engine,fidelity'

async function p29FmeaStep(page, L) {
  const byId = id => page.locator(`[data-testid="${id}"]`)
  const res = {}
  step('P29 (B2) the Guided Results header and FMEA table')
  const h1 = (await page.locator('h1').allTextContents()).map(t => t.trim())
  check(h1.includes('Reliability results') && !h1.includes('Optimization results'),
    `page header title "Reliability results" (h1: ${h1.join(' | ')})`)
  check(await byId('fmea-table').getAttribute('data-guided') === '1', 'fmea-table data-guided="1"')
  const cells = await page.evaluate(() =>
    [...document.querySelectorAll('[data-testid="fmea-table"] td')].map(td => (td.textContent ?? '').trim()))
  const bad = cells.filter(t => /^(copt|lp_proxy|A|B|C|D)$/.test(t))
  check(cells.length > 0 && bad.length === 0, `no class letter / engine id in ${cells.length} cells${bad.length ? `: ${bad.join(', ')}` : ''}`)

  step('P29 (B3) genset_1 says why it costs €0')
  const genset = page.locator('[data-testid="fmea-table"] tbody tr', { hasText: 'genset_1' }).first()
  const gText = ((await genset.textContent()) ?? '').trim()
  res.genset_1 = gText
  check(gText.includes('no shortfall'), `genset_1 row: "${gText.slice(0, 160)}"`)
  await shot(page, `p29-${L}-fmea-guided`)

  step('P29 (B3) exports: GET /api/results/fmea_modes adds only zero_reason; the CSV bytes are unchanged')
  const modes = await api('GET', '/api/results/fmea_modes')
  const rows = modes?.per_mode ?? []
  check(rows.length > 0 && rows.every(r => 'zero_reason' in r && P29_REASONS.has(r.zero_reason)),
    `every per_mode row carries zero_reason (${rows.map(r => `${r.name}=${r.zero_reason}`).join(', ')})`)
  const extra = [...new Set(rows.flatMap(r => Object.keys(r)).filter(k => k !== 'zero_reason' && !P29_BASE_MODE_KEYS.has(k) && !C14_DELTA_EUE_KEYS.has(k)))]
  check(extra.length === 0, `no other new key on per_mode${extra.length ? `: ${extra.join(', ')}` : ''}`)
  fs.writeFileSync(path.join(args.out, 'p29-fmea_modes.json'), JSON.stringify(modes, null, 2))
  const csvButton = page.getByRole('button', { name: 'CSV', exact: true })
  const download = async () => {
    const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 30_000 }), csvButton.click()])
    return fs.readFileSync(await dl.path())
  }
  const withKey = await download()
  // The pre-phase payload: the same rows without the key, served to the tab
  // by a route; the tab re-reads on remount once its 5 s staleTime passed.
  await page.route('**/api/results/fmea_modes', async route => {
    const r = await route.fetch()
    const body = await r.json()
    for (const m of body?.per_mode ?? []) delete m.zero_reason
    await route.fulfill({ response: r, json: body })
  })
  try {
    await byId('results-tab-adequacy').click()
    await sleep(5500)
    const reread = page.waitForResponse(r => r.url().includes('/api/results/fmea_modes'), { timeout: 30_000 })
    await byId('results-tab-fmea').click()
    await reread
    await page.waitForFunction(() =>
      ![...document.querySelectorAll('[data-testid="fmea-table"] tbody td')]
        .some(td => (td.textContent ?? '').includes('no shortfall')), null, { timeout: 30_000 })
    const withoutKey = await download()
    check(withKey.equals(withoutKey), `CSV bytes equal with and without zero_reason (${withKey.length} bytes)`)
    const header = withKey.toString('utf8').split('\r\n')[0]
    check(header === P29_CSV_HEADER, `CSV header unchanged: ${header}`)
    fs.writeFileSync(path.join(args.out, 'p29-fmea_worksheet.csv'), withKey)
  } finally {
    await page.unroute('**/api/results/fmea_modes')
  }
  // Back to the live rows (the reason text returns) before P26 goes on.
  await byId('results-tab-adequacy').click()
  await sleep(5500)
  await byId('results-tab-fmea').click()
  await page.waitForFunction(() =>
    [...document.querySelectorAll('[data-testid="fmea-table"] tbody td')]
      .some(td => (td.textContent ?? '').includes('no shortfall')), null, { timeout: 30_000 })
  ok('live rows back: genset_1 says "no shortfall" again')
  return res
}

// ── P30 (deferred spec 2026-09-28 §5.9) ─────────────────────────────────────
async function p30TaggingLinkStep(page) {
  const byId = id => page.locator(`[data-testid="${id}"]`)
  step('P30 (B4, B7) tagging tour: the box on the Bus step; a Link opened later is step 2/2')
  await tourBoxCheck(page, 'tagging-bus')
  const counter = async () => ((await byId('guide-tour').locator('div').first().textContent()) ?? '').trim()
  const c0 = await counter()
  check(/·\s*1\/1$/.test(c0), `counter before any Link is open: "${c0}" (the Link step is not counted yet)`)
  const links = await api('GET', '/api/network/links')
  const link = links.find(l => l.eh_role === 'grid_import') ?? links[0]
  check(Boolean(link), `a Link to open: ${link?.name}`)
  const search = page.getByPlaceholder('Search components…')
  await search.fill(link.name)
  const hit = page.locator('button:visible', { hasText: link.name }).filter({ hasText: /Link ·/ }).first()
  await hit.waitFor({ state: 'visible', timeout: 15_000 })
  await hit.click()
  await byId('props-edit-link').waitFor({ state: 'visible', timeout: 15_000 })
  await byId('props-edit-link').click()
  await byId('eh-link-role').waitFor({ state: 'visible', timeout: 15_000 })
  ok(`Link ${link.name} in Edit on the Properties panel`)
  await page.waitForFunction(() => /·\s*1\/2$/.test(
    (document.querySelector('[data-testid="guide-tour"] div')?.textContent ?? '').trim()),
  null, { timeout: 10_000 })
  check((await byId('guide-next').textContent()).trim() === 'Next',
    `counter now "${await counter()}" and the button reads Next`)
  await byId('guide-next').click()
  await page.locator('[data-testid="guide-tour"][data-step-target="eh-link-role"]')
    .waitFor({ state: 'visible', timeout: 10_000 })
  const c2 = await counter()
  check(/·\s*2\/2$/.test(c2), `the Link step shows with counter "${c2}"`)
  check(!(await byId('guide-step-missing').isVisible().catch(() => false)), 'no "not on screen" note on the Link step')
  await tourBoxCheck(page, 'tagging-link')
  await byId('guide-next').click()
  await byId('guide-tour').waitFor({ state: 'detached', timeout: 10_000 })
  ok('Done closes the tour')
}

async function phaseP30(browser) {
  const { project: p229 } = await phaseP229(browser)
  // P24 creates the data center under its default name again, so the P22.9
  // project moves out of the way first (as P27b does).
  const moved = 'P30 Data Center'
  await api('POST', `/api/projects/${encodeURIComponent(p229)}/rename`, { new_name: moved })
  ok(`P22.9 project renamed: ${p229} → ${moved}`)
  await phaseP24(browser)

  step('P30 (B5) POST /api/simulation/preflight on each template → no gen_zero_costs')
  for (const [id, name] of Object.entries(TEMPLATE_NAMES)) {
    await api('POST', `/api/projects/${encodeURIComponent(name)}/activate`)
    const meta = await api('GET', '/api/network/meta')
    const pf = await api('POST', '/api/simulation/preflight')
    const codes = (pf.issues ?? []).map(i => i.code)
    fs.writeFileSync(path.join(args.out, `p30-preflight-${id}.json`), JSON.stringify(pf, null, 2))
    check(!pf.deferred && meta.loaded_project === name && !codes.includes('gen_zero_costs'),
      `${name}: preflight ok=${pf.ok}, ${pf.warnings} warning(s) [${codes.join(', ') || 'none'}], no gen_zero_costs`)
  }

  step('P30 (B6) the New-project dialog shows the real projects root')
  const root = path.join(RUN, 'projects')
  const settings = await api('GET', '/api/local-settings')
  check(settings.projects_root === root, `GET /api/local-settings projects_root = ${settings.projects_root}`)
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  try {
    const page = await ctx.newPage()
    const byId = id => page.locator(`[data-testid="${id}"]`)
    await page.goto(`${WEB}/projects`, { waitUntil: 'domcontentloaded' })
    // "New project" opens the wizard on its Blank tab (ProjectsHomePage).
    await page.getByRole('button', { name: 'New project', exact: true }).first().click()
    await byId('new-project-wizard').waitFor({ state: 'visible', timeout: 15_000 })
    await byId('new-project-saved-to').waitFor({ state: 'visible', timeout: 15_000 })
    const line = ((await byId('new-project-saved-to').textContent()) ?? '').trim()
    // P30 gate B6-1: the root only — the allocator may change the folder name.
    check(line === `Saved in a folder named after the project, under ${root}/`,
      `"${line}"`)
    await shot(page, 'p30-new-project-saved-to')
  } finally {
    await ctx.close()
  }
}

// ── P31 (deferred spec §6: C2 toast over Send, C4 real counter) ─────────────
/** Runs in the page from the first document on: every animation frame in
 *  which the "… from template" toast and `chat-send` are both on screen, it
 *  records both boxes and their intersection area. The toast lives ~2 s and
 *  is raised on /projects just before the client-side navigation to /app, so
 *  a one-off read from the test could miss it; the sampler cannot. */
const P31_TOAST_SAMPLER = () => {
  const w = window
  w.__p31 = { frames: 0, onScreenFrames: 0, overlapFrames: 0, maxOverlap: 0, first: null, worst: null, settled: null, toastSeen: false }
  const box = el => { const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height } }
  const visible = b => b.w > 0 && b.h > 0
  const tick = () => {
    const toast = [...document.querySelectorAll('[role="status"]')]
      .find(el => /from template/.test(el.textContent ?? ''))
    // The toast's whole bar (icon + text), not only its text node.
    const bar = toast?.parentElement ?? null
    const send = document.querySelector('[data-testid="chat-send"]')
    if (bar) w.__p31.toastSeen = true
    if (bar && send) {
      const a = box(bar), b = box(send)
      if (visible(a) && visible(b)) {
        const ix = Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x))
        const iy = Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y))
        const area = ix * iy
        const s = { toast: a, send: b, area }
        w.__p31.frames++
        if (!w.__p31.first) w.__p31.first = s
        // The toast slides in from below the viewport; frames with its whole
        // box on screen are the ones a user sees, and there must be some.
        if (a.x >= 0 && a.y >= 0 && a.x + a.w <= innerWidth && a.y + a.h <= innerHeight) {
          w.__p31.onScreenFrames++
          w.__p31.settled = s
        }
        if (area > 0) w.__p31.overlapFrames++
        if (!w.__p31.worst || area > w.__p31.worst.area) w.__p31.worst = s
        w.__p31.maxOverlap = Math.max(w.__p31.maxOverlap, area)
      }
    }
    requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick)
}

/** C2: after "Created “<name>” from template" the toast and Send never
 *  intersect while both are on screen (and they WERE both on screen, so the
 *  check is not vacuous). */
async function p31ToastCheck(page, label) {
  step(`[${label}] P31 (C2): the "from template" toast and chat-send never intersect`)
  await page.waitForFunction(() => window.__p31?.frames > 0, null, { timeout: 30_000 })
    .catch(() => {})
  await shot(page, `p31-${label}-toast-and-send`)
  // Let the toast run out so every frame it shared with Send is sampled.
  await page.waitForFunction(() => ![...document.querySelectorAll('[role="status"]')]
    .some(el => /from template/.test(el.textContent ?? '')), null, { timeout: 30_000 }).catch(() => {})
  const r = await page.evaluate(() => window.__p31)
  info(`P31 toast sampler: ${JSON.stringify(r)}`)
  check(r.toastSeen, 'the "… from template" toast was shown')
  check(r.frames > 0 && r.onScreenFrames > 0,
    `the toast and chat-send were rendered together for ${r.frames} frame(s), ${r.onScreenFrames} with the whole toast `
    + `on screen (toast ${JSON.stringify(r.settled?.toast)}, send ${JSON.stringify(r.settled?.send)})`)
  check(r.maxOverlap === 0,
    `toast box ∩ chat-send box = ∅ in every shared frame (max overlap ${r.maxOverlap} px², `
    + `toast ${JSON.stringify(r.worst?.toast)}, send ${JSON.stringify(r.worst?.send)})`)
  return r
}

async function phaseP31(browser) {
  const p26 = await phaseP26(browser)
  for (const r of p26) check(r.p31Toast?.onScreenFrames > 0 && r.p31Toast.maxOverlap === 0,
    `[${r.id}] toast ∩ Send = ∅ over ${r.p31Toast?.frames} shared frame(s) (${r.p31Toast?.onScreenFrames} fully on screen)`)
  const dc = p26.find(r => r.id === 'eh_datacenter')?.project
  check(!!dc, `P26 data-center project: ${dc}`)
  await b4StudyReadFailure(browser, dc, [], { selfTest: args.selfTest })
  return p26
}

async function phaseP29(browser) {
  const p26 = await phaseP26(browser)
  const dc = p26.find(r => r.id === 'eh_datacenter')
  check(!!dc?.p29, 'P29 checks ran on the data-center FMEA step')
  info(`P29: genset_1 row "${dc.p29.genset_1.slice(0, 120)}"`)
  return p26
}

// ── the P33b extension (spec 2026-10-06 §5) ────────────────────────────────
// Base: P28 (which carries P26). Inside P28 (C): the H2 study survives the
// template creations and activations (10a, no re-run); after one bus edit the
// greeting and the Results card both say "edited since" without a reload; an
// undo is read back by the next request (step 0) and keeps the record; Expert
// shows nothing new; after save + backend restart + activate the study is
// still known and still reads edited (D-1).
async function phaseP33b(browser) {
  return phaseP28(browser, { p33b: true })
}

async function phaseP28(browser, { p33b = false } = {}) {
  const p26 = await phaseP26(browser)
  const mg = p26.find(r => r.id === 'eh_microgrid')?.project
  const h2 = p26.find(r => r.id === 'eh_h2_hub')?.project
  check(!!mg && !!h2, `P26 projects: microgrid=${mg}, h2=${h2}`)

  // (A) the P22.9 send-gate step, bound to a second ready profile
  step('P28 (A) a second auth:none profile; one turn binds the session to it (Expert, microgrid project)')
  await api('PUT', `/api/chat/settings/llm/profiles/${STUB_PROFILE_2}`, {
    label: 'Smoke stub 2', preset: 'custom', wire: 'openai',
    base_url: `http://127.0.0.1:${STUB_PORT}/v1`, model: 'stub-model',
    tools: true, vision: false, auth: 'none', fallback_model: null, max_output_tokens: null,
  })
  check((await api('GET', '/api/chat/health')).active_profile?.id === STUB_PROFILE,
    `the stub profile ${STUB_PROFILE} is active`)
  {
    const t = await p28Context(browser, mg, 'expert')
    const { page, byId } = t
    try {
      await t.openDock()
      await page.selectOption('[data-testid="chat-model-select"]', STUB_PROFILE_2)
      // same wire as the active stub: no cross-wire confirm
      check((await byId('chat-profile-switch-confirm').count()) === 0, 'same-wire pick: no confirm')
      await byId('chat-input').fill('hello from P28')
      await byId('chat-send').click()
      await page.waitForFunction(() => !document.querySelector('[data-testid="chat-abort"]'), null, { timeout: 60_000 })
      await page.getByText('Saved.').first().waitFor({ timeout: 30_000 })
      const body = JSON.parse(t.streamBodies.at(-1) ?? '{}')
      check(body.profile_id === STUB_PROFILE_2, `the turn was sent with profile_id=${body.profile_id}`)

      step(`P28 (A) the active profile → ${ANTHROPIC_PROFILE} (no key); reload → Send follows the bound profile`)
      await api('POST', '/api/chat/settings/llm/active', { profile_id: ANTHROPIC_PROFILE })
      const h = await api('GET', '/api/chat/health')
      check(h.active_profile?.id === ANTHROPIC_PROFILE && h.chat_ready === false,
        `health: active=${h.active_profile?.id}, chat_ready=${h.chat_ready}`)
      await page.reload({ waitUntil: 'domcontentloaded' })
      await t.openDock()
      await page.getByText('hello from P28').first().waitFor({ timeout: 30_000 })
      const hist = await api('GET', '/api/chat/history')
      check(hist.bound_profile_id === STUB_PROFILE_2, `GET /api/chat/history.bound_profile_id=${hist.bound_profile_id}`)
      const profs = await api('GET', '/api/chat/profiles')
      const ready = Object.fromEntries(profs.profiles.map(p => [p.id, p.chat_ready]))
      check(ready[ANTHROPIC_PROFILE] === false && ready[STUB_PROFILE] === true && ready[STUB_PROFILE_2] === true,
        `GET /api/chat/profiles (local mode answers): ${ANTHROPIC_PROFILE}=${ready[ANTHROPIC_PROFILE]}, ${STUB_PROFILE}=${ready[STUB_PROFILE]}, ${STUB_PROFILE_2}=${ready[STUB_PROFILE_2]}`)
      await byId('chat-input').fill('typed after reload')
      await page.waitForFunction(() => document.querySelector('[data-testid="chat-send"]')?.disabled === false,
        null, { timeout: 15_000 })
      await sleep(1500)
      check((await t.sendDisabled()) === false, 'chat-send enabled with text typed (bound to a ready profile)')
      check((await byId('chat-send-gate').count()) === 0, 'no chat-send-gate')
      check(await byId('chat-model-select').inputValue() === STUB_PROFILE_2, `the dropdown shows ${STUB_PROFILE_2}`)
      check((await byId('chat-launch-greeting').count()) === 0,
        'the greeting is not shown (the transcript has the turn) — its key offer is checked in (B)')
      await shot(page, 'p28-a-bound-send-enabled')
      await byId('chat-input').fill('')
    } catch (e) { await t.fail('a', e) } finally { await t.context.close() }
  }

  // (B) the key offer follows a picked ready non-active profile
  step('P28 (B) the key offer: shown for the keyless active profile, hidden once a ready profile is picked (H2 project)')
  {
    const t = await p28Context(browser, h2, 'expert')
    const { page, byId } = t
    try {
      await t.openDock()
      await byId('chat-launch-greeting').waitFor({ state: 'visible', timeout: 30_000 })
      await byId('chat-launch-key-offer').waitFor({ state: 'visible', timeout: 15_000 })
      ok('control: the key offer shows while the effective profile is the keyless Anthropic one')
      await byId('chat-input').fill('hello')
      await page.waitForFunction(() => document.querySelector('[data-testid="chat-send"]')?.disabled === true,
        null, { timeout: 15_000 })
      check(await byId('chat-send-gate').isVisible(), 'control: Send gated, key form inline')
      await page.selectOption('[data-testid="chat-model-select"]', STUB_PROFILE_2)
      await byId('chat-profile-switch-confirm-btn').click()
      await page.waitForFunction(() => !document.querySelector('[data-testid="chat-launch-key-offer"]'),
        null, { timeout: 15_000 })
      check((await byId('chat-launch-key-offer').count()) === 0, `picked ${STUB_PROFILE_2}: no key offer`)
      await byId('chat-input').fill('hello')
      await page.waitForFunction(() => document.querySelector('[data-testid="chat-send"]')?.disabled === false,
        null, { timeout: 15_000 })
      check((await byId('chat-send-gate').count()) === 0, `picked ${STUB_PROFILE_2}: Send enabled, no chat-send-gate`)
      await shot(page, 'p28-b-picked-no-key-offer')
    } catch (e) { await t.fail('b', e) } finally { await t.context.close() }
  }

  // (C) Guided: the finished study, then staleness. The foreground Solve runs
  // BEFORE any edit (P33b reorder): once edits are tracked, the P28_STALE
  // sentence is true only while no edit has happened since the study.
  step(`P28 (C) Guided on the H2 project after its study: results in Hub design; a later solve → the stale sentence${p33b ? '; P33b: an edit → "edited since" on both surfaces, undo, Expert, restart' : ''}`)
  {
    let t = await p28Context(browser, h2, 'guided')
    let { page, byId } = t
    const solveText = () => page.evaluate(() => document.querySelector('[data-testid="chat-launch-solve"]')?.textContent ?? '')
    const waitSolve = (w, timeout) => page.waitForFunction(
      x => document.querySelector('[data-testid="chat-launch-solve"]')?.textContent === x, w, { timeout })
    const toResults = async () => {
      if (!(await byId('hub-card-results').isVisible().catch(() => false))) await byId('hub-rail-step-results').click()
      await byId('hub-card-results').waitFor({ state: 'visible', timeout: 30_000 })
    }
    try {
      await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 60_000 })
      await t.openDock()
      const st0 = (await rawApi('GET', '/api/results/eh_study')).json
      if (p33b) {
        // (C0, 10a): P26 studied H2, then two template creations and two
        // activations left it behind — the record is still there, no re-run.
        check(st0?.status === 'done', `(C0) re-activated H2: eh_study.status=${st0?.status} without a re-run (10a)`)
      } else if (st0?.status !== 'done') {
        // Before P33b re-activating the project did not bring P26's study
        // record back (the hub rail was at Site again): run the study here.
        await byId('hub-card-site').waitFor({ state: 'visible', timeout: 60_000 })
        await byId('hub-next-site').click()
        await page.waitForFunction(() => !document.querySelector('[data-testid="hub-goal-run"]')?.disabled,
          null, { timeout: 30_000 })
        await byId('hub-goal-run').click()
        await byId('hub-card-results').waitFor({ state: 'visible', timeout: 10 * 60_000 })
        check((await api('GET', '/api/results/eh_study'))?.status === 'done', 'the hub study ran from the Goal card: done')
      } else {
        info('(C) the H2 study record survived re-activation (P33b 10a in the tree)')
      }
      await waitSolve(P28_DONE, 30_000)
      ok(`greeting: "${P28_DONE}"`)
      const review0 = await api('GET', '/api/results/eh_review')
      check(review0?.stale === false, `eh_review.stale=${review0?.stale} before`)
      const rev0 = (await api('GET', '/api/network/undo/info')).network_revision
      if (p33b) {
        const s1 = await api('GET', '/api/results/eh_study')
        check(s1?.edited_since_study === false, `(C1) eh_study.edited_since_study=${s1?.edited_since_study}`)
        check(Number.isInteger(rev0), `(C1) /undo/info.network_revision=${rev0}`)
      }

      // (C2) the foreground Solve, before any edit
      const run = await rawApi('POST', '/api/simulation/run')
      check(run.status < 300, `POST /api/simulation/run → ${run.status}`)
      const until = Date.now() + 5 * 60_000
      let st = null
      await sleep(1000)
      while (Date.now() < until) {
        st = await api('GET', '/api/simulation/status')
        if (!st.running) break
        await sleep(1000)
      }
      check(st && !st.running && st.dispatch === 'fresh', `foreground solve finished: status=${st?.status}, dispatch=${st?.dispatch}`)
      const review2 = await api('GET', '/api/results/eh_review')
      check(review2?.stale === true, `eh_review.stale=${review2?.stale} after the solve`)
      if (p33b) {
        check(review2?.edited_since_study === false, `(C2) a Solve is not an edit: eh_review.edited_since_study=${review2?.edited_since_study}`)
        const revS = (await api('GET', '/api/network/undo/info')).network_revision
        check(revS === rev0, `(C2) the Solve did not bump the revision (${revS} === ${rev0})`)
      }
      await page.reload({ waitUntil: 'domcontentloaded' })
      await t.openDock()
      const t0 = Date.now()
      await waitSolve(P28_STALE, 5_000)
      ok(`greeting after the solve (${((Date.now() - t0) / 1000).toFixed(1)} s): "${P28_STALE}"`)
      await shot(page, 'p28-c-guided-stale')

      if (p33b) {
        // (C3) one bus edit — a full-row Asset write — and no reload
        step('P33b (C3) one bus edit, no reload: greeting and Results card both say "edited since" within 5 s')
        await toResults()
        await byId('hub-results-stale').waitFor({ state: 'visible', timeout: 15_000 })
        const bus = (await api('GET', '/api/network/buses'))[0]
        const x0 = Number(bus.x ?? 0)
        const r = await rawApi('PUT', `/api/network/buses/${encodeURIComponent(bus.name)}`, { ...bus, x: x0 + 0.001 })
        check(r.status === 200, `edited bus ${bus.name} (PUT ${r.status})`)
        const t1 = Date.now()
        await waitSolve(P33B_EDITED, 5_000)
        await byId('hub-results-edited').waitFor({ state: 'visible', timeout: Math.max(500, 5_000 - (Date.now() - t1)) })
        ok(`(C3) both surfaces say "edited since" ${((Date.now() - t1) / 1000).toFixed(1)} s after the edit, no reload`)
        check((await byId('hub-results-edited').textContent()) === P33B_EDITED_CARD, `(C3) card: "${P33B_EDITED_CARD}"`)
        check((await byId('hub-results-stale').count()) === 0, '(C3) one banner: hub-results-stale is gone')
        const s3 = await api('GET', '/api/results/eh_study')
        const r3 = await api('GET', '/api/results/eh_review')
        const u3 = await api('GET', '/api/network/undo/info')
        check(s3?.edited_since_study === true, `(C3) eh_study.edited_since_study=${s3?.edited_since_study}`)
        check(r3?.stale === true && r3?.edited_since_study === true,
          `(C3) eh_review.stale=${r3?.stale}, edited_since_study=${r3?.edited_since_study}`)
        check(u3.network_revision === rev0 + 1, `(C3) /undo/info.network_revision=${u3.network_revision} === ${rev0} + 1`)
        await shot(page, 'p33b-c3-edited-greeting-and-card')

        // (C4) undo: read back by the next request (step 0), the record kept
        step('P33b (C4) undo: the next request reads the pre-edit value; the record is kept; still "edited since"')
        const u = await rawApi('POST', '/api/network/undo')
        check(u.status === 200, `POST /api/network/undo → ${u.status}`)
        const back = (await api('GET', '/api/network/buses')).find(b => b.name === bus.name)
        check(Number(back?.x) === x0, `(C4) GET buses after the undo: x=${back?.x} (pre-edit ${x0})`)
        const s4 = await api('GET', '/api/results/eh_study')
        check(s4?.status === 'done' && s4?.edited_since_study === true,
          `(C4) eh_study.status=${s4?.status}, edited_since_study=${s4?.edited_since_study} (monotonic: an undo is an edit)`)
        const rev4 = (await api('GET', '/api/network/undo/info')).network_revision
        check(rev4 === rev0 + 2, `(C4) /undo/info.network_revision=${rev4} === ${rev0} + 2`)
        await sleep(3500)
        info(`(C4) greeting after the undo: "${await solveText()}" (the counter is monotonic — the known limitation)`)
        check(await solveText() === P33B_EDITED, '(C4) the greeting still reads the edited sentence')

        // (C5) Expert shows nothing new (D-4)
        step('P33b (C5) Expert: the EH reference-design panel shows no "edited since"')
        await byId('hub-results-open-report').click()
        await byId('results-tab-adequacy').waitFor({ state: 'visible', timeout: 30_000 })
        await byId('ui-mode-expert').click()
        await page.waitForFunction(() =>
          document.querySelector('[data-testid="ui-mode-expert"]')?.getAttribute('aria-pressed') === 'true',
        null, { timeout: 15_000 })
        await byId('results-tab-adequacy').waitFor({ state: 'visible', timeout: 30_000 })
        await sleep(1500)
        check((await byId('hub-results-edited').count()) === 0, '(C5) Expert: no hub-results-edited')
        const bodyText = await page.evaluate(() => document.body.innerText)
        check(!/edited since/i.test(bodyText), '(C5) Expert: no text containing "edited since"')
        await shot(page, 'p33b-c5-expert-unchanged')
        await byId('ui-mode-guided').click()
        await page.waitForFunction(() =>
          document.querySelector('[data-testid="ui-mode-guided"]')?.getAttribute('aria-pressed') === 'true',
        null, { timeout: 15_000 })

        // (E2, D-1) save, restart the backend, activate: still known, still edited
        step('P33b (E2) save → backend restart → activate: the study is still known and still reads edited (D-1)')
        await api('POST', `/api/projects/${encodeURIComponent(h2)}`)
        await t.context.close()
        await stop('uvicorn')
        startBackend()
        await waitFor(`${API}/api/health`, 'uvicorn (restarted)', 180_000)
        ok('uvicorn restarted on the same RUN dirs; /api/health 200')
        await api('POST', `/api/projects/${encodeURIComponent(h2)}/activate`)
        const s5 = (await rawApi('GET', '/api/results/eh_study'))
        check(s5.status === 200 && s5.json?.status === 'done' && s5.json?.edited_since_study === true,
          `(E2) eh_study ${s5.status}: status=${s5.json?.status}, edited_since_study=${s5.json?.edited_since_study}`)
        const rev5 = (await api('GET', '/api/network/undo/info')).network_revision
        check(rev5 === rev0 + 2, `(E2) /undo/info.network_revision=${rev5} === ${rev0} + 2 after the restart`)
        t = await p28Context(browser, h2, 'guided');
        ({ page, byId } = t)
        await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 60_000 })
        await t.openDock()
        await byId('hub-card-results').waitFor({ state: 'visible', timeout: 30_000 })
        ok('(E2) the hub rail opens at Results after the restart')
        await waitSolve(P33B_EDITED, 30_000)
        await byId('hub-results-edited').waitFor({ state: 'visible', timeout: 15_000 })
        ok('(E2) after the restart: the greeting and the card read "edited since"')
        await shot(page, 'p33b-e2-after-restart-edited')

        // …then a fresh study from the Goal card clears it
        const before = (await api('GET', '/api/results/eh_study')).started_at
        await byId('hub-rail-step-goal').click()
        await page.waitForFunction(() => !document.querySelector('[data-testid="hub-goal-run"]')?.disabled,
          null, { timeout: 30_000 })
        await byId('hub-goal-run').click()
        const untilS = Date.now() + 10 * 60_000
        let s6 = null
        while (Date.now() < untilS) {
          s6 = await api('GET', '/api/results/eh_study')
          if (s6?.started_at !== before && s6?.status !== 'running') break
          await sleep(1000)
        }
        check(s6?.status === 'done' && s6?.edited_since_study === false,
          `(E2) a new study from the Goal card: status=${s6?.status}, edited_since_study=${s6?.edited_since_study}`)
        await toResults()
        await sleep(1500)
        check((await byId('hub-results-edited').count()) === 0, '(E2) after the new study: no edited banner')
        const g6 = await solveText()
        info(`(E2) greeting after the new study: "${g6}"`)
        await waitSolve(P28_DONE, 15_000)
        ok(`(E2) greeting after the new study: "${P28_DONE}"`)
        await shot(page, 'p33b-e2-rerun-clean')
      }
    } catch (e) { await t.fail('c', e) } finally { await t.context.close().catch(() => {}) }
  }

  // (D) C6 on a fresh project; Expert keeps its sentence
  step('P28 (D) a fresh template project: Guided → the C6 sentence; Expert → "Not solved yet."')
  {
    const created = await api('POST', `/api/projects/from_template/eh_h2_hub?name=${encodeURIComponent(`p28-fresh-${Date.now().toString(36)}`)}`)
    const fresh = created?.imported
    check(!!fresh, `fresh project ${fresh}`)
    const t = await p28Context(browser, fresh, 'guided')
    const { page, byId } = t
    try {
      await byId('hub-design-panel').waitFor({ state: 'visible', timeout: 60_000 })
      await t.openDock()
      await page.waitForFunction(w => document.querySelector('[data-testid="chat-launch-solve"]')?.textContent === w,
        P28_C6, { timeout: 30_000 })
      ok(`Guided greeting: "${P28_C6}"`)
      await shot(page, 'p28-d-guided-c6')
      await byId('ui-mode-expert').click()
      await page.waitForFunction(() => document.querySelector('[data-testid="chat-launch-solve"]')?.textContent === 'Not solved yet.',
        null, { timeout: 15_000 })
      ok('Expert greeting: "Not solved yet."')
      await shot(page, 'p28-d-expert-not-solved')
    } catch (e) { await t.fail('d', e) } finally { await t.context.close() }
  }
}

// ── main ────────────────────────────────────────────────────────────────────
let startBackend = () => { throw new ToolingError('backend not configured yet') }
let code = 0
let browser
try {
  console.log(`smoke-guided --phase ${args.phase} --template ${args.template}${args.selfTest ? ' --self-test' : ''}`)
  console.log(`out: ${args.out}   run dir: ${RUN}`)

  step('self-check: Playwright launches a headless browser')
  let chromium
  try {
    ({ chromium } = createRequire(import.meta.url)(PLAYWRIGHT))
    const b = await chromium.launch({ headless: true })
    const p = await b.newPage()
    await p.goto('about:blank')
    await b.close()
  } catch (e) {
    throw new ToolingError(`Playwright self-check failed: ${e.message}`)
  }
  ok(`playwright at ${PLAYWRIGHT}, browsers at ${process.env.PLAYWRIGHT_BROWSERS_PATH}`)

  step('start uvicorn (local mode, no API key, scratch dirs) and Vite')
  for (const port of [8000, 5173, STUB_PORT]) {
    if (!(await portFree(port))) throw new ToolingError(`port ${port} is already in use`)
  }
  const appData = path.join(RUN, 'appdata')
  const projects = path.join(RUN, 'projects')
  fs.mkdirSync(appData, { recursive: true })
  fs.mkdirSync(projects, { recursive: true })
  const env = { ...process.env,
    PYPSAGUI_LOCAL_MODE: '1', PYPSAGUI_APP_DATA_DIR: appData, PYPSAGUI_PROJECTS_ROOT: projects,
    PYTHONPATH: `${REPO}:${BACKEND}` }
  delete env.ANTHROPIC_API_KEY
  // Kept so P27b can start the backend again on the same RUN dirs and env.
  startBackend = () => start('uvicorn', PYTHON,
    ['-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000'], { cwd: BACKEND, env })
  startBackend()
  start('vite', path.join(FRONTEND, 'node_modules', '.bin', 'vite'),
    ['--host', '127.0.0.1', '--port', '5173', '--strictPort'], { cwd: FRONTEND, env: process.env })
  await waitFor(`${API}/api/health`, 'uvicorn', 180_000)
  await waitFor(`${WEB}/`, 'vite', 60_000, r => r.status < 500)
  ok('uvicorn :8000 and vite :5173 answering')

  browser = await chromium.launch({ headless: true })
  if (args.phase === 'P22.9') await phaseP229(browser)
  else if (args.phase === 'P24-BE') await phaseP229(browser, { reviewChecks: true })
  else if (args.phase === 'P23') await phaseP23(browser)
  else if (args.phase === 'P24') await phaseP24(browser)
  else if (args.phase === 'P25') await phaseP25(browser)
  else if (args.phase === 'P26') await phaseP26(browser)
  else if (args.phase === 'P27a') await phaseP27a(browser)
  else if (args.phase === 'P27b') await phaseP27b(browser)
  else if (args.phase === 'P28') await phaseP28(browser)
  else if (args.phase === 'P29') await phaseP29(browser)
  else if (args.phase === 'P30') await phaseP30(browser)
  else if (args.phase === 'P31') await phaseP31(browser)
  else if (args.phase === 'P32') await phaseP32(browser)
  else if (args.phase === 'P33b') await phaseP33b(browser)
  console.log(`\nPASS — ${shots.length} screenshots in ${args.out}`)
} catch (e) {
  code = e instanceof ToolingError ? 3 : 1
  console.error(`\n${code === 3 ? 'TOOLING FAILURE' : 'FAIL'} — ${e.message}`)
} finally {
  if (browser) await browser.close().catch(() => {})
  await stopAll()
  if (!args.keep) fs.rmSync(path.join(RUN, 'appdata'), { recursive: true, force: true })
  if (!args.keep) fs.rmSync(path.join(RUN, 'projects'), { recursive: true, force: true })
}
process.exit(code)
