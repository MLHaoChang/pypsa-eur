// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE walk-through: every click path that joins the screens, then every site, version and state at three widths.
//   node check.mjs <prototype.html>
import { createRequire } from 'node:module'
import path from 'node:path'
import assert from 'node:assert/strict'
const { chromium } = createRequire(import.meta.url)('playwright')
const file = `file://${path.resolve(process.argv[2])}`, browser = await chromium.launch(), errs = []
const open = async (width = 1360) => {
  const p = await browser.newPage({ viewport: { width, height: 1000 } }); p.setDefaultTimeout(6000)
  p.on('pageerror', e => errs.push(`${p.url().split('#')[1]}: ${e.message}`)); p.on('console', m => m.type() === 'error' && errs.push(`${p.url().split('#')[1]}: ${m.text()}`))
  return p
}
const view = async (p, hash) => { await p.goto('about:blank'); await p.goto(`${file}#bar=0&${hash}`); await p.locator('main').waitFor() }
const marks = p => p.locator('[data-marks] > span').allInnerTexts()
const part = (p, i) => p.locator('ol[aria-label="Parts of the goal"] button').nth(i).click()

async function walk() {
  const p = await open(); await p.goto(file)
  const has = async t => assert.ok(await p.getByText(t).first().isVisible(), String(t))
  const button = (name, o = {}) => p.getByRole('button', { name, ...o }).first().click()
  // Look at another set and come back.
  await button('Show as table'); await button(/^Show 1 generator \+ second transformer/); await has(/You are looking at 1 generator \+ second transformer for € 7\.6 m/)
  assert.match(await p.locator('[data-block=verdict] h2').innerText(), /^The simulation cannot decide yet whether € 25\.0 m/, 'the headline stays on the proposed design'); await button('Back to the proposed design')
  // The Summary line, and the links between the screens.
  await p.getByRole('tab', { name: 'Summary' }).click(); await button(/Integrated design: reliability goal not decided, not validated/); await has('The proposed design adds')
  await button('Look at them ›'); await has('Values the calculation still needs'); assert.equal(await p.getByRole('button', { name: 'Save goal' }).isDisabled(), true); await has(/Nothing new to save/)
  await button('Confirm all proposed values'); await has(/No proposed value is left to confirm\. 1 has no value yet/); await has(/Saving makes the last result out of date/)
  assert.equal(await p.getByRole('button', { name: 'Save goal' }).isEnabled(), true, 'a value still missing never blocks')
  // A wrong value blocks Save and says why; both modes hold the same goal.
  const field = p.getByLabel('Expected shortfall, h per year', { exact: true })
  await part(p, 1); await field.fill(''); await has('Cannot be saved: “Expected shortfall” has no value yet.'); await has('Lowest investment with a grid connection of 40 MW. Expected shortfall: no value yet.'); await field.fill('2'); await has('Lowest investment with at most 2 h of shortfall a year and a grid connection of 40 MW.')
  await button('Expert'); assert.equal(await field.inputValue(), '2'); await button('Go to Readiness and run ›'); await has(/changes that are not saved/)
  await button('Change the goal ›'); await button('Save goal'); await button(/Results & reports/); await has(/The goal changed after this run/); await has(/at most 3 h of shortfall/)
  await button('Go to Readiness and run ›'); await has(/at most 2 h of shortfall/); await button('Run integrated design'); await has('Step 2 of 3: upgrades'); await has(/The figures below are from the run of/)
  await button('Cancel the run'); await has('A new run starts from the beginning.')
  await p.getByLabel('Version', { exact: true }).selectOption('full'); await button('Resume'); await has('Step 3 of 4: full outage simulation'); await button('Show the finished run'); assert.deepEqual(await marks(p), ['Reliability goal not decided', 'Not validated'])
  // Another baseline changes that table only.
  const answer = () => p.locator('[data-block=verdict]').innerText()
  for (const s of ['dc', 'microgrid']) { await view(p, `screen=result&site=${s}&version=full`); const before = await answer(); await p.getByLabel('Compared with').selectOption('bare'); await has(/Only this table changes\./); assert.equal(await answer(), before) }
  await has(/Not calculated: Without its own units/)
  await view(p, 'screen=result'); await has('not judged: the simulation works in steps of one hour')
  // A part of the site with the same limit asks for nothing more; with a stricter one it does.
  await view(p, 'screen=goal&site=microgrid&mode=expert'); await has(/Asks for nothing more/); await p.getByLabel('Expected shortfall, hospital, h per year').fill('1'); assert.equal(await p.getByText(/Asks for nothing more/).count(), 0)
  // The make-up period and the product goal are inputs.
  await view(p, 'screen=goal&site=hydrogen&mode=expert'); await p.getByLabel(/A missed delivery still counts/).fill('10'); await has(/made up within 10 days/); await p.getByRole('spinbutton', { name: /^Hydrogen delivered/ }).fill('101'); await has(/cannot be more than 100 %/)
  await p.close()
}

/** The word (VALIDATED-1): once, marked as an example, with its three lists. Every other result names what is missing. */
async function word() {
  const p = await open(), text = s => p.locator(s).innerText()
  await view(p, 'screen=result&version=full&state=validated'); assert.deepEqual(await marks(p), ['Reliability goal reached', 'Validated'])
  assert.match(await text('[data-example]'), /^Example\. None of the nine templates/); assert.equal(await p.locator('[data-not-covered] li').count(), 7); assert.match(await text('[data-assumed]'), /Failure rates and repair times: .*and \d+ more/)
  assert.match(await text('[data-basis]'), /Common causes other than the ones counted in this run/)
  // The range in the headline holds what was added, line by line: 0.55 from the simulation, 1.015 added, 1.565 together.
  assert.match(await text('[data-added]'), /Upper end of the simulation\s*0\.55\d* h\/yr[^]*Switchgear faults, boards in two sections[^]*0\.700 h\/yr[^]*0\.015 h\/yr[^]*0\.100 h\/yr[^]*0\.200 h\/yr[^]*Upper end with these effects\s*1\.565 h\/yr/); assert.match(await text('[data-block=verdict]'), /range 0\.5 to 1\.6/)
  await p.getByRole('button', { name: 'Show all' }).click(); assert.doesNotMatch(await text('[data-assumed]'), /more/)
  // A default that the user keeps stays assumed.
  const go = name => p.getByRole('button', { name }).first().click()
  await view(p, 'screen=result&version=full'); const kept = await text('[data-assumed]'); await go('Look at them ›'); await go('Confirm all proposed values'); await go('Save goal'); await go('Go to Readiness and run ›'); await go('Run integrated design')
  await go('Show the finished run'); assert.equal(await text('[data-assumed]'), kept, 'a kept default stays assumed')
  for (const site of STAGED) { await view(p, `screen=result&version=full&site=${site}`); const open = await p.locator('[data-block=periods]').getByText(/not checked/).count(); if (open) assert.match(await text('[data-basis]'), /One grid check was not made for \d{4}/, `${site}: a missing check of any period is named`) }
  await view(p, 'screen=result&version=full'); assert.match(await text('[data-added]'), /Switchgear faults[^]*\+ 2\.700 h\/yr[^]*not judged or not checked\s*\+ 0\.300 h\/yr[^]*3\.865 h\/yr/)
  assert.match(await text('[data-block=verdict]'), /Rooftop solar has no failure data\. The goal counts as reached only when every unit has them\./); assert.equal(await p.locator('[data-example]').count(), 0)
  // While a unit has no failure data, no set “would reach” the goal, a cheaper one that breaks a rule neither.
  await view(p, 'screen=result'); assert.match(await text('[data-rule]'), /a cheaper set has its whole range within the goal: € 19\.2 m, 3 generators/); await view(p, 'screen=result&version=full')
  // The switchgear line stands in hours, says when it decides, and is not there for a delivery goal or a quick estimate.
  assert.match(await text('[data-switchgear]'), /^Of the 3\.9 h\/yr at the upper end, 2\.7 come from switchgear faults\. Their failure rate is assumed, with repair around the clock\. They alone decide the answer/)
  await view(p, 'screen=result&version=full&site=microgrid'); assert.match(await text('[data-switchgear]'), /^Of the 2\.8 h\/yr at the upper end, 2\.1 come from switchgear faults\. Their failure rate is assumed, with repair around the clock\.$/)
  for (const q of ['site=hydrogen', 'state=quick', 'state=not_reached']) { await view(p, `screen=result&version=full&${q}`); assert.equal(await p.locator('[data-switchgear]').count(), 0, q) }
  await view(p, 'screen=result&version=full&state=goal_reached'); assert.match(await text('[data-example]'), /^Example\. .*As shipped, no template reads “reached”/)
  // What only some studies have: a bus that must stay on, and maintenance windows on hours that stand for the whole year.
  for (const [q, bus, season] of [['site=dc', 1, 1], ['site=dc&state=validated', 1, 0], ['site=microgrid', 0, 0]]) { await view(p, `screen=result&version=full&${q}`); for (const [t, n] of [['must-stay-on bus', 2 * bus], ['have no season', season]]) assert.equal(await p.locator('[data-not-covered] li', { hasText: t }).count(), n, `${q}: ${t}`) }
  await view(p, 'screen=result&version=full&site=concentrator'); assert.match(await text('[data-added]'), /Added to the upper end of the range/)
  await view(p, 'screen=result&site=microgrid'); assert.match(await text('[data-not-covered]'), /other than the ones counted/)
  // As printed: the end of the simulation and every row add up to the end shown, for each goal.
  for (const site of SITES) for (const state of ['reached', 'undecided', 'not_reached', ...(site === 'dc' ? ['goal_reached'] : [])]) for (const version of ['first', 'full']) {
    if (version === 'first' && STAGED.includes(site)) continue
    await view(p, `screen=result&version=${version}&site=${site}&state=${state}`)
    for (const rows of await p.locator('[data-added] ul').evaluateAll(all => all.map(u => [...u.querySelectorAll('li')].map(l => [l.firstChild.textContent, l.lastChild.textContent])))) {
      const value = x => Number(x.replace('−', '-').replace(/[^0-9.-]/g, '')), sims = rows.filter(([k]) => / end of the simulation/.test(k)), ends = rows.filter(([k]) => / end with these effects/.test(k)), extra = rows.filter(([, x]) => /^[+−]/.test(x)).reduce((n, [, x]) => n + value(x), 0)
      if (!sims.length) continue
      assert.equal(sims.length, ends.length); sims.forEach(([, x], i) => assert.ok(Math.abs(value(x) + extra - value(ends[i][1])) < 1e-9, `${site} ${version} ${state}: ${x} and ${extra} do not add up to ${ends[i][1]}`))
    }
  }
  await view(p, 'screen=result&site=ammonia&version=full'); assert.match(await text('[data-block=verdict]'), /synthesis unit[^]*have no failure data\. The goal counts as reached only when every unit has them/)
  for (const site of SITES) {
    await view(p, `screen=result&version=full&site=${site}`); assert.equal(await p.locator('[data-marks]').getByText('Validated', { exact: true }).count(), 0); assert.ok(await p.getByRole('heading', { name: 'Missing for “validated”' }).isVisible())
    assert.equal(await p.getByText(/^· ?The model covers/).or(p.locator('[data-basis] li', { hasText: 'The model covers' })).count(), site === 'hybrid' ? 0 : 1, `${site}: hours of the model`)
    await view(p, `screen=result&version=full&site=${site}&state=validated`); if (site !== 'dc') assert.equal(await p.locator('[data-example]').count(), 0, `${site}: the example stands once`)
  }
  // The disabled Save button can be read: 4.5 : 1 in both themes.
  for (const theme of ['light', 'dark']) {
    await view(p, `screen=goal&theme=${theme}`); const c = await p.getByRole('button', { name: 'Save goal' }).evaluate(b => {
      const px = (...layers) => { const g = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d'); for (const l of layers) { g.fillStyle = l; g.fillRect(0, 0, 1, 1) } return [...g.getImageData(0, 0, 1, 1).data].slice(0, 3) }
      const lum = q => q.map(v => v / 255).map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0)
      const s = getComputedStyle(b), base = getComputedStyle(document.body).backgroundColor, [x, y] = [lum(px(base, s.backgroundColor)), lum(px(base, s.backgroundColor, s.color))]
      return s.opacity === '1' ? (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05) : 0 })
    assert.ok(c >= 4.5, `disabled Save, ${theme}: ${c}`)
  }
  await p.close()
}

/** The report part says what the page says: every sentence of the answer, the same figures, and no figure without a current result. */
async function report(sites) {
  const p = await open(), flat = t => t.replace(/\s+/g, ' ').trim()
  for (const site of sites) for (const version of ['first', 'full']) for (const state of ['reached', 'undecided', 'not_reached', 'check_fails', ...(site === 'dc' ? ['goal_reached', 'rule_only', ...(version === 'full' ? ['validated'] : [])] : [])]) {
    const at = `report ${site} ${version} ${state}`, q = `site=${site}&version=${version}&state=${state}`
    if (version === 'first' && STAGED.includes(site)) { await view(p, `screen=report&${q}`); assert.match(await p.locator('[data-report]').innerText(), /Not established: the integrated design does not cover projects with investment periods yet\./, at); continue }
    await view(p, `screen=result&${q}`)
    const page = await p.evaluate(() => { const v = document.querySelector('[data-block=verdict]'), words = e => { const c = e.cloneNode(true); c.querySelectorAll('button, [aria-hidden]').forEach(b => b.remove()); return c.textContent }
      return { marks: [...v.querySelectorAll('[data-marks] > span')].map(words), lines: [...v.querySelectorAll(':scope > h2, :scope > p:not([data-example]), [data-basis] > div:first-child > div:first-child li, [data-not-covered] li')].map(words), added: [...v.querySelectorAll('[data-added] ul li')].map(l => [l.firstChild.textContent, l.lastChild.textContent]) } })
    await view(p, `screen=report&${q}`); const text = flat(await p.locator('[data-report]').innerText())
    assert.ok(text.includes(`${page.marks.join('. ')}.`), `${at}: the marks`)
    for (const l of page.lines.map(flat)) assert.ok(text.includes(l), `${at}: the page says “${l}”`)
    const cells = (await p.locator('[data-report] tr').evaluateAll(r => r.map(x => [...x.cells].map(c => c.textContent)))).map(r => r.join('|')); for (const [a, b] of page.added.filter(x => x[0] !== x[1])) assert.ok(cells.includes(`${a}|${b}`), `${at}: ${a}`)
    assert.equal(await p.locator('[data-report] button').count(), 0, at)
  }
  for (const [state, why] of [['stale', 'the project changed'], ['empty', 'has not run'], ['no_goal', 'no reliability goal'], ['running_old', 'under way'], ['failed', 'the last run failed'], ['quick', 'only a quick estimate, which is not a result']]) {
    await view(p, `screen=report&version=full&state=${state}`); const t = await p.locator('[data-report]').innerText(); assert.match(t, new RegExp(`Not established: .*${why}`), state); assert.doesNotMatch(t, /[0-9]/, `${state}: no figure`)
  }
  await p.close()
}

/** Every text of the answer block at 4.5 : 1, in both themes. */
async function contrast() {
  const p = await open()
  for (const theme of ['light', 'dark']) for (const state of ['validated', 'goal_reached', 'reached', 'undecided', 'not_reached', 'check_fails', 'quick', 'stale']) {
    await view(p, `screen=result&version=full&theme=${theme}&state=${state}`)
    const low = await p.evaluate(() => {
      const g = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true })
      const px = l => { g.clearRect(0, 0, 1, 1); for (const c of l) { g.fillStyle = c; g.fillRect(0, 0, 1, 1) } return [...g.getImageData(0, 0, 1, 1).data].slice(0, 3) }
      const lum = q => q.map(v => v / 255).map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0)
      return [...document.querySelectorAll('[data-block=verdict] *')].filter(e => [...e.childNodes].some(t => t.nodeType === 3 && t.textContent.trim())).flatMap(e => {
        const l = []; for (let x = e; x; x = x.parentElement) l.unshift(getComputedStyle(x).backgroundColor)
        const [a, t] = [lum(px(l)), lum(px([...l, getComputedStyle(e).color]))], c = (Math.max(a, t) + 0.05) / (Math.min(a, t) + 0.05)
        return c < 4.5 ? [`${c.toFixed(2)} ${e.textContent.slice(0, 40)}`] : []
      })
    })
    assert.deepEqual([...new Set(low)], [], `${theme} ${state}: contrast`)
  }
  await p.close()
}

const SITES = ['dc', 'dc_staged', 'microgrid', 'microgrid_staged', 'hydrogen', 'hydrogen_staged', 'hybrid', 'ammonia', 'concentrator'], STAGED = ['dc_staged', 'microgrid_staged', 'hydrogen_staged', 'ammonia', 'concentrator']
const num = t => Number(t.replace(/[^0-9.]/g, ''))
/** The two marks, from the owner's rules and not from the page's code. Every template has units without failure data, so only the marked examples read “reached”. */
const COMPLETE = ['goal_reached', 'not_needed', 'validated']
function expected(site, version, state) {
  const no = version === 'first' ? 'Not validated: no load flow of the outage states' : 'Not validated'
  if (state === 'quick') return ['Quick estimate', 'Not validated: no load flow of the outage states']
  const goal = ['not_reached', 'rule_only'].includes(state) ? 'not reached' : site === 'dc' && COMPLETE.includes(state) ? 'reached' : 'not decided'
  return [`Reliability goal ${goal}`, ...(state === 'check_fails' ? ['1 grid check fails'] : []), state === 'validated' && goal === 'reached' ? 'Validated' : no]
}
/** Measured once the charts have settled: they take their width a moment after the page. */
const sideways = async p => { let x = 1; for (let i = 0; i < 10 && x > 0; i++) { if (i) await p.waitForTimeout(100); x = await over(p) } return x }
const over = p => p.evaluate(() => { const m = document.querySelector('main'); return Math.max(m.scrollWidth - m.clientWidth, document.documentElement.scrollWidth - innerWidth) })
async function states(p, site, version) {
  const all = ['reached', 'undecided', 'not_needed', 'check_fails', 'not_reached', 'running', 'running_old', 'stopped', 'failed', 'stale', 'empty', 'no_goal', ...(version === 'full' ? ['quick'] : []), ...(site === 'dc' ? ['rule_only', 'goal_reached', ...(version === 'full' ? ['validated'] : [])] : [])]
  for (const state of all) {
    const at = `${site} ${version} ${state}`; await view(p, `screen=result&site=${site}&version=${version}&state=${state}`)
    if (version === 'first' && STAGED.includes(site)) { assert.equal((await p.locator('main > div').last().innerText()).trim(), 'The integrated design does not cover projects with investment periods yet.', at); continue }
    if (['empty', 'no_goal', 'running'].includes(state)) { assert.equal(await p.locator('[data-block=verdict]').count(), 0, at); continue }
    assert.deepEqual(await marks(p), expected(site, version, state), at)
    const ys = await p.locator('[data-curve] .recharts-yAxis .recharts-cartesian-axis-tick-value').allTextContents(); assert.ok(ys.length >= 3 && ys.every(t => Number(t) >= 0), `${at}: cost axis ${ys}`)
    if (!await p.locator('[data-block=causes]').count()) continue
    const cells = await p.locator('[data-block=causes] tbody tr').evaluateAll(rows => rows.map(r => [...r.querySelectorAll('td:not([aria-hidden])')].map(c => c.innerText)))
    const lines = cells.slice(0, -1), sum = cells.at(-1).map(num)
    sum.forEach((x, k) => assert.ok(Math.abs(lines.reduce((a, l) => a + (l[k].startsWith('<') ? 0 : num(l[k])), 0) - x) < 1e-6, `${at}: causes do not add up`))
    if (sum.length === 2) for (const l of lines) assert.ok(num(l[1]) <= num(l[0]), `${at}: a cause grows from ${l[0]} to ${l[1]}`)
  }
}
/** No line and no other text runs through a label of the diagram. “UPS” stands on a box of its own that covers the line. */
async function diagram(p, site) {
  await view(p, `screen=result&site=${site}&version=full`); const outages = await p.getByLabel('Outage', { exact: true }).locator('option').evaluateAll(o => o.map(x => x.value))
  for (const o of outages) {
    await p.getByLabel('Outage', { exact: true }).selectOption(o)
    for (const when of await p.getByRole('button', { name: /switching over$/ }).all()) { await when.click(); await clash(p, `${site} ${o} ${await when.innerText()}`) }
    await clash(p, `${site} ${o}`)
  }
}
const clash = async (p, at) => assert.deepEqual(await p.locator('[data-block=outage] svg[role=img]').evaluate(svg => {
  const boxes = [...svg.querySelectorAll('text')].filter(t => t.textContent !== 'UPS').map(t => ({ t: t.textContent, b: t.getBBox() })), out = [], view = svg.viewBox.baseVal
  const inside = (b, x, y) => x > b.x + 0.5 && x < b.x + b.width - 0.5 && y > b.y + 2 && y < b.y + b.height - 2
  boxes.forEach(({ t, b }, i) => { if (b.x < 0 || b.x + b.width > view.width || b.y < 0 || b.y + b.height > view.height) out.push(`${t} is cut off`)
    boxes.slice(i + 1).forEach(q => { if (b.x < q.b.x + q.b.width && q.b.x < b.x + b.width && b.y + 2 < q.b.y + q.b.height - 2 && q.b.y + 2 < b.y + b.height - 2) out.push(`${t} / ${q.t}`) }) })
  for (const s of svg.querySelectorAll('path, circle')) { if (s.closest('[transform]')) continue
    for (let l = 0, n = s.getTotalLength(); l <= n; l += 2) { const q = s.getPointAtLength(l), hit = boxes.find(x => inside(x.b, q.x, q.y)); if (hit) { out.push(`a line runs through ${hit.t}`); break } } }
  return [...new Set(out)]
}), [], at)
async function widths(width) {
  const p = await open(width)
  for (const site of SITES) for (const q of ['screen=result&version=full', 'screen=result&version=full&mode=expert&state=not_reached', 'screen=result&version=full&state=running_old', 'screen=goal&version=full&mode=expert', 'screen=goal&version=full', 'screen=run&version=full', 'screen=report&version=full']) {
    await view(p, `${q}&site=${site}`); assert.ok(await sideways(p) <= 0, `${width} px, ${site}, ${q}: scrolls sideways`)
    if (q === 'screen=goal&version=full') for (const i of [1, 2, 3, 4]) { await part(p, i); assert.ok(await sideways(p) <= 0, `${width} px, ${site}, goal part ${i + 1}: scrolls sideways`) }
  }
  await p.close()
}
const jobs = [['walk', walk], ['word', word], ['contrast', contrast], ['report 1', () => report(SITES.slice(0, 5))], ['report 2', () => report(SITES.slice(5))], ...[390, 1024, 1360].map(w => [`${w} px`, () => widths(w)]), ...SITES.flatMap(s => [[s, async () => { const p = await open(); await states(p, s, 'first'); await diagram(p, s); await p.close() }], [`${s} full`, async () => { const p = await open(); await states(p, s, 'full'); await p.close() }]])]
const bad = []; let next = 0
await Promise.all(Array.from({ length: 6 }, async () => { while (next < jobs.length) { const [name, run] = jobs[next++]; await run().catch(e => bad.push(`${name}: ${e.message}`)) } }))
await browser.close()
for (const b of [...bad, ...errs]) console.log(b)
console.log(bad.length + errs.length ? 'walk-through FAILED' : 'walk-through ok'); process.exitCode = bad.length + errs.length ? 1 : 0
