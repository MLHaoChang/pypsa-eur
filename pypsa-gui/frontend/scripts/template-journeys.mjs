/** Template end-to-end journeys (E2E-TEMPLATES-1, step 2).
 *
 * One journey per workflow template: template -> sections 1-9 (set-up, then readiness) ->
 * readiness -> run -> wait -> results -> decide/compare -> report, Guided and
 * Expert, every hand-off asserted. Decisions go through the UI. Gaps found in
 * step 1 (.scratch/template-e2e/issues/01-08) are expected failures keyed to
 * their issue: an open gap passes as "xfail", a fixed gap FAILS the run until
 * its marker is removed, so a fix flips the step green.
 *
 *   npm run build
 *   PYPSA_COMPOSER_PYTHON=<test-env-python> node scripts/template-journeys.mjs \
 *     [--mode short|full] [--template eh_datacenter,eh_h2_hub] [--out <dir>]
 *
 * short: the PR-CI journey, one per template, default study budget (the pack's
 *        eh_study profile: 2 solves, or the template's own budget_solves),
 *        budget under SHORT_BUDGET_S (or the template's own short_budget_s).
 * full:  the scheduled journey: adds the goal decision and its hand-off into a
 *        second run, and the Expert switch (ten section blocks, goal still saved
 *        in Guided afterwards). The gap predicates also edit in Guided and read
 *        back in Expert (gap 02). An edit made in Expert (Solver settings goal) is read back in
 *        Guided. Every mode exports the results workbook (.xlsx) after the .docx. Not done: Keep-all-defaults, the
 *        report's content. The staged concentrator runs its study to the verdict in
 *        short mode too: its default horizon is one 1,030-h window per period and its
 *        template sets 6 calculation steps (owner decision TE0912-HORIZON-1).
 * full, data-centre hub only (template-e2e 31): after the goal steps it runs the dispatch solve from Results > Summary,
 *        runs the Grid study and reads the PCC compliance table of the Grid code tab, edits an asset in an Expert
 *        panel and reads it back, and last re-imports the input workbook exported above as a new project (the
 *        new project opens, so it goes last). After the dispatch solve it runs the investment case and the business
 *        case from the GPU-cloud preset with DEMO prices to a project NPV, then a negative control (coherence 19 AC4).
 * No model, no paid inference (chat is out of scope, KEY-LATER-1).
 */
import path from 'node:path'
import fs from 'node:fs/promises'
import JSZip from 'jszip'
import { headerKeepsItsPlaces } from './header-places.mjs'
import * as L from './template-journeys-lib.mjs'
import { biggestRiskProblem } from './template-journeys-risk.mjs'
import { verdictProblem } from './template-journeys-verdict.mjs'
import { STEP_DECIDE, STEP_EXTRA_JOURNEYS, isShortSkip, shortSkipReason } from './template-journeys-skips.mjs'

const { assert } = L
const args = process.argv.slice(2)
const opt = (name, fallback) => { const i = args.indexOf(`--${name}`); return i >= 0 ? args[i + 1] : fallback }
const mode = opt('mode', 'short')
assert(['short', 'full'].includes(mode), '--mode must be short or full')
// A study draws until its goal is decided (E4-32), up to 256,000 draws: the longest template takes 211 s on a fast CI
// runner and over 300 s on a slow one. Accuracy goes before speed here (ACCURACY-FIRST-1).
const SHORT_BUDGET_S = 900
// A wait on a UI condition (an element appears, enables, opens). It returns the moment the condition holds, so a
// generous bound costs nothing on a fast run and stops a loaded CI runner failing a step on timing.
const UI_WAIT_MS = 30000
const shortBudget = t => t.short_budget_s ?? SHORT_BUDGET_S
const runTimeoutMs = t => (mode === 'short' ? shortBudget(t) : 3000) * 1000

const siteForm = async page => {
  await page.getByTestId('site-type-hospital').click()
  const more = page.getByRole('button', { name: /^More/ })
  if (await more.isVisible().catch(() => false)) await more.click()
  await page.getByTestId('site-create').click()
}
const dcForm = async page => { await page.getByTestId('dc-form-create').click() }

/** The allowed shortfall is stored once and edited in the card "Goal of the integrated design": its old places in
 *  Guided's section 8 (`hub`) and Expert's Solver settings (`solver`) show the value with a link to that card. */
const GOAL_CHECK_MS = 90000
const GOAL_ROW = '[id="integrated-goal-row-lole/all_load//any"]'
const sharedGoal = (page, place) => page.getByTestId(`${place}-goal-lole-shared`)
/** The hours a year the old place shows, as text ("2"); null where it shows no limit. */
async function shownGoal(page, place) {
  const row = sharedGoal(page, place)
  await row.waitFor({ timeout: UI_WAIT_MS })
  return (await row.innerText()).match(/([\d.]+) h a year/)?.[1] ?? null
}
/** Waits until the old place shows `hours`: it reads the stored goal again after a save. */
async function showsGoal(page, place, hours) {
  await page.waitForFunction(([id, h]) => new RegExp(`(^|[^\\d.])${h} h a year`).test(
    document.querySelector(`[data-testid="${id}"]`)?.textContent ?? ''), [`${place}-goal-lole-shared`, hours], { timeout: UI_WAIT_MS })
}
/** Follows the link from the old place to the card, types the hours there and saves, as a user does. */
async function saveGoalInCard(page, place, hours) {
  await sharedGoal(page, place).getByRole('button', { name: /^Change it in/ }).click()
  // A site with a delivery goal proposes no hours: the row is there, unticked, and the user ticks it to type.
  const tick = page.locator(`${GOAL_ROW} input[type="checkbox"]`)
  await tick.waitFor({ timeout: UI_WAIT_MS })
  await tick.check()
  const input = page.locator(`${GOAL_ROW} input[type="number"]`)
  await input.waitFor({ timeout: UI_WAIT_MS })
  await input.fill(hours)
  // Wait on the write itself: the card's "Saved." also stands there after an earlier save.
  // The card's own button: the reliability card beside it has a "Save goal" too. It stays disabled while the card
  // checks the typed value against the project, which takes longer on a large site than a click waits.
  const save = page.getByTestId('integrated-goal').getByRole('button', { name: 'Save goal', exact: true })
  const [stored] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'PUT'
      && new URL(r.url()).pathname === '/api/simulation/solver_config', { timeout: GOAL_CHECK_MS + UI_WAIT_MS }),
    save.click({ timeout: GOAL_CHECK_MS }),
  ])
  assert.ok(stored.ok(), 'Save goal did not store the goal')
  await page.locator('#integrated-goal-why').getByText('Saved.', { exact: true }).waitFor({ timeout: UI_WAIT_MS })
  assert.equal(await input.inputValue(), hours, 'the card does not show the saved goal')
}

/** id, card name in the wizard, optional form, goal: the template asks for a reliability goal.
 *  short_budget_s: the staged concentrator's study draws 256,000 years, all needed for each period's own answer (E4-32).
 *  Measured 272 s, about 305 s expected on a CI runner, plus a margin of more than half.
 *  The verdict of your own site and of the staged microgrid lies between a good and a bad case of the assumed failure
 *  data, so their studies simulate up to 24 cases after outages of up to seven weeks: 857 s and 301 s measured. */
const TEMPLATES = [
  { id: 'eh_datacenter', card: 'Data Center Energy Hub', form: dcForm, goal: true, dc: true },
  { id: 'eh_datacenter_staged', card: 'Data Center Energy Hub (staged growth)', form: dcForm, goal: true, dc: true },
  { id: 'eh_site', card: 'Set up your own site', form: siteForm, goal: true, noSite: true, short_budget_s: 1500 },
  { id: 'eh_microgrid', card: 'Island Microgrid', goal: true, offgrid: true },
  { id: 'eh_microgrid_staged', card: 'Island Microgrid (staged growth)', goal: true, offgrid: true, short_budget_s: 900 },
  { id: 'eh_h2_hub', card: 'Industrial Hydrogen Hub', goal: true, processes: true },
  { id: 'eh_h2_hub_staged', card: 'Industrial Hydrogen Hub (staged growth)', goal: true, processes: true },
  { id: 'eh_ammonia_staged', card: 'Green Ammonia Hub (staged growth)', goal: true, processes: true },
  { id: 'eh_concentrator_staged', card: 'Mining Concentrator (staged growth)', goal: true, processes: true, short_budget_s: 480 },
  { id: 'eh_ipp_hybrid', card: 'Renewables IPP with battery', goal: false, run: false },
]
const only = opt('template') ? opt('template').split(',') : null
const selected = TEMPLATES.filter(t => !only || only.includes(t.id))
assert(selected.length, 'No template matches --template')

const SECTIONS = ['Project & site', 'Carriers & processes', 'Connection & grid', 'Loads & demand', 'Assets & sizing',
  'Time series & profiles', 'Commercial & parties', 'Scenarios & optimisation', 'Readiness and run']
const RAW_NAME = /\b[a-z]+(_[a-z0-9]+)+\b/g

const out = opt('out', process.env.TEMPLATE_JOURNEYS_ARTIFACTS || await L.tmpdir('template-journeys-'))
await fs.mkdir(out, { recursive: true })
const storage = await L.tmpdir('template-journeys-storage-')  // kept out of the uploaded artifacts: it holds the fixture credentials
// The server's log goes with the pictures; the rest of its storage holds the fixture credentials.
const keepLog = () => fs.copyFile(path.join(storage, 'backend.log'), path.join(out, 'server.log')).catch(error => console.error(`server log not kept: ${error.message}`))
const keepLogAndFail = async error => { await keepLog(); throw error }
const { child, base, credentials_file: credentials } = await L.startBackend(storage).catch(keepLogAndFail)
const browser = await L.openBrowser().catch(keepLogAndFail)
const results = []

const panelText = async ctx => (await ctx.page.getByTestId('hub-design-panel').innerText()).replace(/\n+/g, ' | ')

// template-e2e 11: the H2 hub, ammonia and IPP templates have no verdict; the same place says so.
const verdictOf = page => page.getByTestId('hub-results-verdict').or(page.getByTestId('hub-results-no-verdict'))

async function runStudy(ctx, t, label) {
  await L.step(ctx, `${label}: run the study from section 9`, async () => {
    await L.goSection(ctx, 'Readiness and run')
    await ctx.page.getByTestId('hub-run-start').click()
  })
  const started = Date.now()
  await L.step(ctx, `${label}: wait for the verdict`, async () => {
    try {
      await verdictOf(ctx.page).waitFor({ timeout: runTimeoutMs(t) })
    } catch (error) {
      const seconds = Math.round((Date.now() - started) / 1000)
      ctx.runSeconds ??= seconds
      const running = await ctx.page.getByTestId('hub-run-running').innerText({ timeout: 2000 }).catch(() => 'no running line')
      error.message = `no verdict ${seconds} s after the start (${running.replace(/\s+/g, ' ').slice(0, 160)}): ${error.message}`
      throw error
    }
  })
  return Math.round((Date.now() - started) / 1000)
}

/** Expert sidebar: open a Results tab by its label (the Results group lists the tabs). */
async function openResultsTab(ctx, group, label) {
  const { page } = ctx
  await L.chooseMode(ctx, 'Expert')
  // The sidebar row toggles the panel: click it only when the Results panel is not open.
  const groupButton = page.getByTestId(`results-group-${group}`)
  if (!(await groupButton.isVisible())) await page.getByText('Results', { exact: true }).locator('visible=true').first().click()
  await groupButton.click()
  await page.getByText(label, { exact: true }).locator('visible=true').first().click()
}

/** DEMO values for the business-case journey only (owner decision DCBC-REV-PRICE-1): illustrative, never a
 *  preset, fixture or template value. The revenue price is the one cell a user types: the preset fills every cost
 *  cell it carries (coherence 19b), and the journey asserts each one before it types anything. */
const DEMO = {
  revenue: { 'GPU-hours': 2.75 },  // DEMO price per GPU-hour, inside the preset's public hint range
}

/** The cost cells the GPU-cloud preset fills (coherence 19b, GK B (96) C9), each with its own locator: the two
 *  quantities linked to the site's IT load, and the prices from the defaults pack. Staff and Network and
 *  bandwidth have no public per-kW price, so the preset leaves them out as rows to add (owner decision
 *  DCCOH19B-Q7-1): their price cells must not be there. */
const FILLED = {
  linked: {
    'Quantity from, Facility, shell and M&E': 'linked:it_mw_added@1',
    'Quantity from, IT hardware': 'linked:gpus_added@1',
  },
  priced: { 'Price, IT hardware': 35402 },
  absent: ['Price, Staff', 'Price, Network and bandwidth'],
}

/** The investment case from Results > Commercial & finance, then the business case: apply the GPU-cloud preset,
 *  type the DEMO prices, save, run, and read the project NPV (`bc-kpi-project_npv`). The deliberate break is the
 *  negative control: kW per GPU set to 0 must be refused with the validator's own words before anything runs. */
async function investmentAndBusinessCase(ctx) {
  const { page } = ctx
  const tab = name => page.getByRole('tab', { name, exact: true })
  await L.step(ctx, 'Investment case: run it from Results > Commercial & finance', async () => {
    await openResultsTab(ctx, 'commercial', 'Investment case')
    await tab('Investment case').click()
    const panel = page.getByTestId('ic-run-panel').last()
    await panel.getByTestId('ic-run').click()
    await page.getByTestId('ic-headline-npv_at_wacc').last().waitFor({ timeout: 600000 })
  })
  await L.step(ctx, 'Business case: the GPU-cloud preset fills kW per GPU as Assumed', async () => {
    await tab('Business case').click()
    await page.getByLabel('Preset variant').selectOption('gpu_cloud')
    await page.getByRole('button', { name: 'Apply preset' }).click()
    const replace = page.getByRole('button', { name: 'Replace', exact: true })
    if (await replace.isVisible().catch(() => false)) await replace.click()
    await page.getByText('Preset applied. Review the lines, then save.').waitFor()
    assert.equal(await page.getByTestId('bc-kw-provenance').innerText(), 'Assumed')
    assert.ok(Number(await page.getByLabel('kW per GPU').inputValue()) > 0, 'the preset left kW per GPU empty')
  })
  await L.step(ctx, 'Business case: type the DEMO revenue price, save, run, and the project NPV shows', async () => {
    for (const [label, source] of Object.entries(FILLED.linked)) {
      assert.equal(await page.getByLabel(label, { exact: true }).inputValue(), source, `${label}: not linked`)
    }
    for (const [label, price] of Object.entries(FILLED.priced)) {
      const v = Number((await page.getByLabel(label, { exact: true }).inputValue()).replace(/[^\d.]/g, ''))
      assert.equal(v, price, `${label}: not the pack price`)
    }
    for (const label of FILLED.absent) {
      assert.equal(await page.getByLabel(label, { exact: true }).count(), 0, `${label}: the preset added it`)
    }
    for (const [line, price] of Object.entries(DEMO.revenue)) await page.getByLabel(`Price, ${line}`).fill(String(price))
    await page.getByRole('button', { name: 'Save the lines' }).click()
    await page.getByText('Lines saved.').waitFor({ timeout: 30000 })
    await page.getByTestId('bc-run-button').click()
    const npv = page.getByTestId('bc-kpi-project_npv')
    await npv.waitFor({ timeout: 600000 })
    const text = (await npv.innerText()).replace(/\s+/g, ' ')
    assert.ok(/\d/.test(text) && !/Not established/i.test(text), `the project NPV is not established: ${text}`)
    await L.shot(ctx, 'business-case-npv')
  })
  // Negative control (GK B P5): a deliberate break must fail with its specific refusal, every full run. If the
  // refusal is removed, the save goes through and this step reports.
  await L.step(ctx, 'control: kW per GPU 0 is refused "kW per GPU: enter a number above 0." and nothing is saved', async () => {
    const field = page.getByLabel('kW per GPU')
    const kept = await field.inputValue()
    await field.fill('0')
    await page.getByRole('button', { name: 'Save the lines' }).click()
    const refusal = page.getByTestId('bc-kw-refusal')
    const shown = await refusal.waitFor({ timeout: 30000 }).then(() => true, () => false)
    assert.ok(shown, 'control: the deliberate break (kW per GPU 0) was not refused')
    assert.equal(await refusal.innerText(), 'kW per GPU: enter a number above 0.')
    assert.equal(await page.getByText('Lines saved.').count(), 0, 'control: the refused value was saved')
    // Leave the case as it was and the page clean, so the next steps start as they do without these.
    await field.fill(kept)
    await page.getByRole('button', { name: 'Save the lines' }).click()
    await page.getByText('Lines saved.').waitFor({ timeout: 30000 })
    await page.reload()
  })
}

async function extraJourneys(ctx, t, projectName) {
  const { page } = ctx
  // The campus file reads the hour-by-hour dispatch solve. On a hub the header Run is the reliability study, and the
  // "Run the solve" link of the Grid connection card starts it too, so the dispatch solve is run from
  // Results > Summary (dispatch: true).
  await L.step(ctx, 'Results > Summary: run the dispatch solve', async () => {
    await L.chooseMode(ctx, 'Expert')
    await page.getByText('Results', { exact: true }).locator('visible=true').first().click()
    await page.getByTestId('results-group-summary').click()
    const solve = page.getByRole('button', { name: /^Run the solve/ })
    if (await solve.waitFor({ timeout: 15000 }).then(() => true, () => false)) {
      await solve.click()
      // The button gives way to the running line at once; the note goes when the solve has finished.
      await page.getByText('The dispatch solve has not run').waitFor({ state: 'hidden', timeout: 900000 })
      await page.getByText(/run active/).waitFor({ state: 'hidden', timeout: 900000 })
    }
    // Either way the step ends solved: a missing button must not let it pass unchecked.
    await page.getByText(/Solve:\s*solved/).first().waitFor({ timeout: 60000 })
  })

  // 1b. Investment case, then the business case from the data-centre preset to a project NPV (coherence 19 AC4).
  await investmentAndBusinessCase(ctx)

  // 2. Grid study: run it, then the Grid code tab shows the PCC compliance table.
  await L.step(ctx, 'Grid study: run it, the Grid code table shows PCC compliance', async () => {
    await L.chooseMode(ctx, 'Expert')
    await page.locator('[data-testid="flow-section-scenarios"]').getByText('Grid study', { exact: true }).first().click()
    // Only inside the panel's own section: the header has a "Run study" too, and until the panel has loaded it is the
    // only one on the page.
    const settings = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Study settings', exact: true }) })
    const runStudyButton = settings.getByRole('button', { name: 'Run study', exact: true })
    // A fresh template has no campus file: the study is offered once the file is drafted from Grid connection.
    const draft = settings.getByTestId('campus-draft-link')
    await draft.or(runStudyButton).first().waitFor()
    if (await draft.isVisible()) {
      await draft.click()  // opens Grid connection, where the campus file is drafted, saved and left
      await page.getByRole('button', { name: 'Draft from project' }).click()
      // Drafting stores the file; Save is offered only for an edit, so there is nothing to save here.
      await page.getByRole('button', { name: 'Draft again' }).waitFor()
      await page.getByText('Back to Scenarios & optimisation').click()
    }
    await runStudyButton.click({ timeout: 60000 })
    // The button reads Queueing… / Running… while the background job runs, then Run study again.
    await settings.getByRole('button', { name: /^(Queueing…|Running…)$/ }).waitFor({ timeout: 60000 })
    await runStudyButton.waitFor({ timeout: 900000 })
    assert.equal(await page.getByTestId('campus-run-status').filter({ hasText: /fail|error|could not/i }).count(), 0,
      'the grid study run failed')
    await openResultsTab(ctx, 'grid', 'Grid code & connection')
    const tab = page.getByTestId('grid-code-tab')
    await tab.waitFor()
    await tab.getByText('PCC compliance').first().waitFor()
    // A finished run draws no status line, so the positive proof is the table: the project is new, no earlier run filled it.
    assert.ok(await tab.locator('tbody tr').count() > 0, 'the Grid code table has no rows')
  })

  // 3. Expert panels (after the grid study: the edit makes the solve out of date): open an asset from the palette, edit, save, close, reopen, read back.
  await L.step(ctx, 'Expert panel: edit a field, save, reopen and read it back', async () => {
    await L.chooseMode(ctx, 'Expert')
    const open = async () => {
      // The palette lists asset fields: the Capacity entry of the grid supply generator opens its editor.
      const palette = page.getByRole('dialog', { name: 'Command palette' })
      await page.keyboard.press('Control+k')
      await palette.waitFor()
      const search = palette.getByRole('combobox')
      await search.fill('capacity')
      await page.waitForTimeout(600)
      await search.press('Enter')
      await palette.waitFor({ state: 'detached' })
      const field = page.locator('[data-field="p_nom"] input').first()
      const edit = page.getByRole('button', { name: 'Edit Generator' })
      await edit.or(field).first().waitFor()
      // The palette's choice opens the editor by itself, a moment after the card: click Edit only if it does not, since
      // the button goes away as the editor opens.
      if (!(await field.waitFor({ timeout: 3000 }).then(() => true, () => false))) await edit.click()
      await field.waitFor()
      return field
    }
    // Product defect, filed as .scratch/template-e2e/issues/77-expert-editor-opens-blank.md: the editor sometimes opens before its fields have loaded and stays blank (Save stays disabled while it loads): close it and open it again.
    const seeded = () => page.waitForFunction(() => document.querySelector('[data-field="p_nom"] input')?.value !== '' && [...document.querySelectorAll('button')].some(b => b.textContent.trim() === 'Save' && !b.disabled), null, { timeout: 10000 }).then(() => true, () => false)
    let field = await open()
    for (let attempt = 0; attempt < 3 && !(await seeded()); attempt++) {
      await page.getByRole('button', { name: /^Close .* editor$/ }).first().click()
      field = await open()
    }
    assert.ok(await seeded(), 'the Expert panel stays blank after three tries')
    const before = Number(await field.inputValue())
    const next = String(Math.round(before) + 7)
    assert.notEqual(String(Math.round(before)), next)
    await field.fill(next)
    await page.getByRole('button', { name: 'Save', exact: true }).first().click()
    await field.waitFor({ state: 'hidden' })  // the editor closes once the save lands
    await page.waitForTimeout(1500)
    await page.reload()
    await L.chooseMode(ctx, 'Expert')
    // Read it back from the server through the Generators table.
    await page.getByText(/^Generators/).locator('visible=true').first().click()
    const row = page.getByRole('row').filter({ hasText: 'grid_supply' }).first()
    await row.waitFor()
    // Read the capacity (p_nom) cell by its column and compare the number exactly. The table shows the raw column names
    // until the field labels have loaded, so wait for the label.
    await page.getByRole('columnheader', { name: 'Capacity (MW)', exact: true }).waitFor()
    const cells = await row.evaluate(tr => {
      const table = tr.closest('table')
      const heads = [...(table?.querySelectorAll('thead th') ?? [])].map(h => h.textContent.trim())
      return { heads, cells: [...tr.children].map(c => c.textContent.trim()) }
    })
    const col = cells.heads.findIndex(h => h === 'Capacity (MW)')
    assert.ok(col >= 0, `the Generators table has no Capacity (MW) column: ${cells.heads.join(' | ')}`)
    const shown = Number(cells.cells[col].replace(/[^0-9.\-]/g, ''))
    assert.equal(shown, Number(next), `the saved capacity ${next} did not read back: the Capacity cell is "${cells.cells[col]}"`)
  })

  // 4. Imports (last: opening the new project leaves the journey's project): the input workbook exported above comes back as a new project.
  await L.step(ctx, 'Import: the exported input workbook opens as a new project', async () => {
    assert.ok(ctx.inputWorkbookFile, 'no input workbook was exported earlier')
    // The app's own New project wizard, Import file tab.
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('chat:open-new-project-wizard')))
    await page.getByRole('button', { name: 'Import file' }).click()
    await page.locator('input[type=file][accept*=".pypsaproj.zip"][accept*=".xlsx"]').setInputFiles(ctx.inputWorkbookFile)
    await page.getByTestId('workbook-counts').waitFor({ timeout: 60000 })
    const newName = `${projectName}-reimport`
    await page.getByTestId('workbook-name').fill(newName)
    await page.getByTestId('workbook-import-btn').click()
    await page.getByTestId('workbook-import-dialog').waitFor({ state: 'detached', timeout: 120000 })
    await page.getByText(newName).first().waitFor({ timeout: 30000 })
  })
}

async function journey(t) {
  const page = await (await browser.contexts())[0].newPage()
  page.setDefaultTimeout(8000)
  const context = page.context()
  const ctx = L.newContext({ page, context, base, out, template: t.id, mode })
  page.on('pageerror', error => ctx.problems.push(String(error)))
  // The hub_design Guide tour opens by itself once per project when the panel settles, and its first step
  // jumps to section 1. On a large template that lands after a step has opened another section and pulls the
  // panel away. The project name is only known after creation, so mark the tour as offered for every project.
  await page.addInitScript(() => {
    const getItem = Storage.prototype.getItem
    Storage.prototype.getItem = function (key) {
      return typeof key === 'string' && key.startsWith('pypsa-guide-offered:hub_design:') ? '1' : getItem.call(this, key)
    }
  })
  try {
    await page.goto(base + '/projects')
    let name
    await L.step(ctx, 'new project from the template card', async () => {
      name = await L.createFromTemplate(ctx, t.card, { form: t.form })
    })
    await L.step(ctx, 'Guided: the flow rail lists sections 1 to 10', async () => {
      await L.chooseMode(ctx, 'Guided')
      await L.ensurePanel(ctx)
      const rail = page.getByRole('navigation', { name: 'Project flow sections' })
      for (const section of [...SECTIONS, 'Results & reports']) {
        await rail.getByRole('button', { name: new RegExp(L.esc(section)) }).first().waitFor()
      }
    })

    // Sections 1-9 open, each with its own content; the raw-name scan (gap 05) reads the same text.
    const texts = {}
    for (const [i, section] of SECTIONS.entries()) {
      await L.step(ctx, `section ${i + 1} opens: ${section}`, async () => {
        await L.goSection(ctx, section)
        await page.locator('[data-testid^="section-view-"], [data-testid^="hub-card-"], [data-testid="hub-run-grid-checks"]').first().waitFor()
        texts[i + 1] = await panelText(ctx)
      })
    }
    await L.step(ctx, 'readiness names what is left and shows the Run control', async () => {
      await L.goSection(ctx, 'Readiness and run')
      await page.getByTestId('hub-design-panel').getByText(/\d+ to do, \d+ to check|0 to do/).first().waitFor({ timeout: 90000 })
      texts[9] = await panelText(ctx)
      // present (maybe disabled) whatever the gaps do; a site with no study renders the optimisation Run instead
      await page.getByTestId(t.run === false ? 'hub-run-solve' : 'hub-run-start').waitFor()
      if (t.run === false) await page.getByTestId('hub-run-solve-why').waitFor()
    })

    // Expected failures (step 1 gaps). Each predicate is the issue's acceptance, as a conjunction, so a
    // wording change or a half fix cannot flip it. A drawer or an Expert jump leaves overlays: reset after each.
    const drawerText = async (section, opener = /^(Edit|Open here)/) => {
      await L.goSection(ctx, section)
      await page.getByRole('button', { name: opener }).first().click({ timeout: UI_WAIT_MS })
      await page.getByTestId('field-drawer').waitFor({ timeout: UI_WAIT_MS })
      return page.getByTestId('field-drawer').innerText()
    }
    // SITE-EXAMPLE-1: a catalogue template starts with an example site, so only the user's own site has no location.
    if (t.noSite) {
      await L.step(ctx, 'section 1 reads incomplete without a location, Run is blocked and the readiness line opens the Latitude/Longitude drawer', async () => {
        await L.goSection(ctx, 'Project & site')
        assert.equal(await page.getByTestId('section-state-project').getAttribute('data-state'), 'incomplete')
        await L.goSection(ctx, 'Readiness and run')
        assert.ok(await page.getByTestId(t.run === false ? 'hub-run-solve' : 'hub-run-start').isDisabled(), 'Run is not blocked')
        await L.shot(ctx, 'readiness-link')
        await page.getByTestId('hub-card-readiness').getByRole('button', { name: /location|latitude/i }).first().click({ timeout: UI_WAIT_MS })
        await L.shot(ctx, 'readiness-link-drawer')
        const drawer = page.getByTestId('field-drawer')
        await drawer.waitFor({ timeout: UI_WAIT_MS })
        await drawer.getByLabel(/Latitude/i).first().waitFor({ timeout: UI_WAIT_MS })
        await drawer.getByLabel(/Longitude/i).first().waitFor({ timeout: UI_WAIT_MS })
      })
      await L.resetOverlays(ctx)
      // An unlocated project cannot run (template-e2e 50, 55, 62): "Run the solve" in a result's not-run
      // state is disabled, says why in the location message and links to the Latitude/Longitude field;
      // nothing is queued (the queue's 422 stays as the server's backstop).
      await L.step(ctx, 'Results > Operation: Run the solve without a location is disabled with the reason and a link to the coordinates', async () => {
        // The readiness link left its Back state and drawer behind: start the Results walk from a clean page.
        await page.reload()
        await L.chooseMode(ctx, 'Expert')
        // The sidebar's Results row, not the canvas's "Results · Run a simulation to enable" pill; its section can
        // start collapsed on a longer template.
        const group = page.getByTestId('results-group-capacity')
        // The sidebar settles after the mode switch: open its Results section only while the row is still missing
        // (a click on an already-open section would close it), and look again after each try.
        const row = page.getByTestId('sidebar-group-results').getByText('Results', { exact: true })
        for (let i = 0; i < 20 && !(await group.isVisible()); i++) {
          if (await row.isVisible()) await row.click({ timeout: UI_WAIT_MS }).catch(() => {})
          else await page.getByTestId('sidebar-section-results').click({ timeout: UI_WAIT_MS }).catch(() => {})
          await group.waitFor({ timeout: 1500 }).catch(() => {})
        }
        await group.click({ timeout: UI_WAIT_MS })
        await page.getByText('Operation', { exact: true }).locator('visible=true').first().click({ timeout: UI_WAIT_MS })
        const run = page.getByRole('button', { name: /^Run the solve/ }).first()
        await run.waitFor({ timeout: UI_WAIT_MS })
        // The flow that says why is read after the tab opens: the button greys when it arrives.
        const disabledBy = Date.now() + UI_WAIT_MS
        while (!(await run.isDisabled()) && Date.now() < disabledBy) await page.waitForTimeout(250)
        assert.ok(await run.isDisabled(), 'Run the solve is not disabled on an unlocated project')
        await page.getByText('The site has no location: set its latitude and longitude before running.').first()
          .waitFor({ timeout: UI_WAIT_MS })
        await L.shot(ctx, 'notsolved-disabled')
        // The reason beside Run must not push the header's last controls out of the window.
        const lastControl = await page.locator('header[data-no-panel-close] > :last-child > :last-child').boundingBox()
        assert.ok(lastControl && lastControl.x + lastControl.width <= page.viewportSize().width, 'the account menu is outside the window')
        await page.getByRole('button', { name: /Set latitude and longitude/ }).first().click({ timeout: UI_WAIT_MS })
        await page.getByLabel(/Latitude/i).first().waitFor({ timeout: UI_WAIT_MS })
        await L.shot(ctx, 'notsolved-link-expert-panel')
        const queue = await (await L.api(ctx, 'GET', '/api/simulation/queue')).json()
        const jobs = Array.isArray(queue) ? queue : queue.jobs
        assert.equal(jobs.filter(job => job.project_id === name).length, 0, 'a refused solve left a queue job')
      })
    } else {
      await L.step(ctx, 'the template starts with an example location, and nothing asks for one', async () => {
        const project = `/api/projects/${encodeURIComponent(name)}`
        const anchor = await (await L.api(ctx, 'GET', `${project}/site-anchor`)).json()
        assert.equal(anchor.anchor?.source, 'example')
        const flow = await L.api(ctx, 'GET', `${project}/flow`)
        assert.ok(flow.ok(), `flow: ${flow.status()}`)
        const body = await flow.text()
        assert.ok(body.includes('"sections"') && !body.includes('site_location_missing'), 'the flow asks for a location')
      })
      await L.resetOverlays(ctx)
    }
    // Once per run: this project still shows why Run is blocked (the header places are read with that reason).
    if (t.noSite) await L.step(ctx, 'the header controls keep their places while the page loads', () => headerKeepsItsPlaces(page))
    await L.resetOverlays(ctx)
    // A missing site location blocks Run (template-e2e 01): confirm the site coordinates, as the drawer does.
    await L.step(ctx, 'confirm the site coordinates so Run is no longer blocked', async () => {
      const url = `/api/projects/${encodeURIComponent(name)}/site-anchor`
      const { revision } = await (await L.api(ctx, 'GET', url)).json()
      const put = await L.api(ctx, 'PUT', url,
        { anchor: { lat: 52.52, lng: 13.4, source: 'manual', confirmed: true }, expected_revision: revision })
      assert.ok(put.ok(), `site anchor: ${put.status()}`)
      await page.reload()
      await L.chooseMode(ctx, 'Guided')
      await L.ensurePanel(ctx)
    })
    if (!t.offgrid) await L.gap(ctx, '02', 'Guided section 3 edits "Connection limit (MW)" and Expert shows the new value under the same label', async () => {
      await L.goSection(ctx, 'Connection & grid')
      const field = page.getByLabel(/^Connection limit \(MW\)/).first()
      await field.waitFor({ timeout: UI_WAIT_MS })
      assert.ok(await field.isEditable(), 'Connection limit is read-only')
      const next = String(Number(await field.inputValue()) + 1)
      await field.fill(next)
      await field.blur()
      await L.chooseMode(ctx, 'Expert')
      await page.locator('[data-testid="flow-section-connection"]').getByText('Grid connection', { exact: true }).first().click({ timeout: UI_WAIT_MS })
      const body = await page.locator('body').innerText()
      assert.match(body, /Connection limit \(MW\)/)
      assert.ok(body.includes(next), `Expert does not show ${next}`)
    })
    await L.resetOverlays(ctx)
    await L.gap(ctx, '03', 'section 2 Edit opens a drawer in Guided; a process unit shows its recipe (inputs per unit) as editable values', async () => {
      const text = await drawerText('Carriers & processes', /^Edit/)
      assert.ok(await page.getByTestId('hub-design-panel').isVisible(), 'the Edit left Guided')
      assert.ok(await page.getByTestId('field-drawer').locator('input, select').count() > 0, 'the drawer has no editable value')
      if (t.processes) assert.match(text, /per (unit|tonne|t|MWh)|recipe|inputs per/i)
    })
    await L.resetOverlays(ctx)
    await L.gap(ctx, '04', 'the load drawer shows the load\'s own peak with the carrier\'s unit in the label, and its PUE or critical share', async () => {
      await drawerText('Loads & demand')
      const peak = page.getByTestId('field-drawer').getByLabel(/^Peak load \(.+\)/).first()
      await peak.waitFor({ timeout: UI_WAIT_MS })
      assert.ok(Number(await peak.inputValue()) > 0, 'peak is empty or zero')
      await page.getByLabel(t.dc ? /PUE/i : /Must stay on|critical share/i).first().waitFor({ timeout: UI_WAIT_MS })
    })
    await L.resetOverlays(ctx)
    await L.gap(ctx, '05', 'no raw snake_case names in Guided sections 1-9, their drawers, the Expert summaries and the Grid study panel', async () => {
      const found = []
      for (const [section, opener] of [['Carriers & processes', /^Edit/], ['Connection & grid', /^Edit/], ['Loads & demand', /^(Edit|Open here)/], ['Assets & sizing', /^(Edit|Open here)/], ['Commercial & parties', /^Edit/]]) {
        try { found.push(await drawerText(section, opener)) } catch { /* a section without a drawer has nothing to scan */ }
        await L.resetOverlays(ctx)
      }
      await L.chooseMode(ctx, 'Expert')
      await page.locator('[data-testid^="flow-section-"]').first().waitFor()
      await page.waitForTimeout(2500)  // the blocks fill after the first paint
      found.push((await page.locator('[data-testid^="flow-section-"]').allInnerTexts()).join(' | '))
      try {
        await page.locator('[data-testid="flow-section-scenarios"]').getByText('Grid study', { exact: true }).first().click({ timeout: UI_WAIT_MS })
        found.push(await page.locator('body').innerText())
      } catch { /* no panel to scan */ }
      const own = new RegExp(`${L.esc(name)}|${L.esc(name.replace(/ /g, '_'))}`, 'g')  // a project name is the user's, not ours
      const raw = [...Object.values(texts), ...found].flatMap(text => text.replace(own, '').match(RAW_NAME) || [])
      assert.equal(raw.length, 0, `raw names: ${[...new Set(raw)].slice(0, 5).join(', ')}`)
    })
    await L.resetOverlays(ctx)
    if (t.goal) await L.gap(ctx, '06', 'the goal editor shows the assumed value the run will use ("No goal yet" gone), and Expert shows the goal', async () => {
      const assumed = (texts[8] || '').match(/Reliability goal \(LOLE\): ([\d.]+) h\/yr/)?.[1]
      assert.ok(assumed, 'the template shows no assumed goal')
      await L.goSection(ctx, 'Scenarios & optimisation')
      assert.equal(await shownGoal(page, 'hub'), assumed, 'section 8 does not show the assumed goal')
      assert.doesNotMatch(await panelText(ctx), /No goal yet/)
      await L.chooseMode(ctx, 'Expert')
      await page.locator('[data-testid="flow-section-scenarios"]').getByText('Grid study', { exact: true }).first().click({ timeout: UI_WAIT_MS })
      assert.match(await page.locator('body').innerText(), new RegExp(`(allowed shortfall|LOLE|reliability goal)[^\\n]{0,80}\\b${assumed}\\b`, 'i'))
    })
    await L.resetOverlays(ctx)
    await L.gap(ctx, '07', 'Guided names the Expert-only fields ("Open in Expert") in sections 1, 3, 5, 7 and 8, and load flexibility in section 4', async () => {
      for (const n of [1, 3, 5, 7, 8]) assert.match(texts[n] || '', /Open in Expert/i, `section ${n}`)
      assert.match(texts[4] || '', /flexib|curtail|defer/i)
    })

    if (t.run === false) {
      // A generation-only site has no study to run: Guided says so and keeps Run off (not a gap in the template, see the PR note).
      await L.step(ctx, 'run is not offered and the reason is named', async () => {
        await L.goSection(ctx, 'Readiness and run')
        await page.getByTestId('hub-run-solve-why').waitFor()
        assert.match(await page.getByTestId('hub-run-solve-why').innerText(), /no reliability study/i)
        assert.equal(await page.getByTestId('hub-run-start').count(), 0, 'the study Run is offered')
      })
      L.skip(ctx, 'workbook export, Expert-edit parity', 'no results: a generation-only site has no study to run')
      assert.equal(ctx.problems.length, 0, `page errors: ${ctx.problems.slice(0, 2).join(' | ')}`)
      return ctx
    }
    await L.step(ctx, 'Guided section 9: the study size set to 2, and the running line counts live "N of 2 calculation steps"', async () => {
      await L.goSection(ctx, 'Readiness and run')
      const size = page.getByLabel(/calculation steps/i).first()
      await size.waitFor({ timeout: UI_WAIT_MS })
      await size.fill('2')
      await page.getByTestId('hub-run-start').click()
      // te 69: the running record carries its live count from the start (0 of 2), so this
      // reads during the run, before any report exists.
      await page.getByTestId('hub-run-running').filter({ hasText: /\d of 2 calculation steps/ })
        .waitFor({ timeout: 30000 })
      await page.getByRole('button', { name: 'Abort' }).click()
    })
    await L.resetOverlays(ctx)
    const seconds = await runStudy(ctx, t, 'first run')
    ctx.runSeconds = seconds
    await L.step(ctx, 'results: verdict with hours per year, a cost in euro and a biggest risk with its cost', async () => {
      const verdict = await verdictOf(page).innerText()
      const wrong = verdictProblem(t.id, verdict)
      assert.ok(!wrong, wrong)
      // The verdict comes from the review; a long plan's report with the risks loads after it.
      await page.getByTestId('hub-results-risks').or(page.getByTestId('hub-results-no-shortfall')).first().waitFor({ timeout: UI_WAIT_MS }).catch(() => {})
      const text = await panelText(ctx)
      assert.match(text, /(Yearly cost|Cost over the plan)[\s\S]{0,120}€\s*\d/, 'no cost in euro')
      const riskProblem = biggestRiskProblem(t.id, text)
      assert.ok(!riskProblem, `${riskProblem}: ${text.match(/Biggest risks.{0,400}/)?.[0] ?? 'the card lists no risks'}`)
      if (mode === 'short') assert.ok(seconds <= shortBudget(t), `study took ${seconds}s, over the ${shortBudget(t)}s short budget`)
    })
    await L.step(ctx, 'section 10 (Results & reports) shows the same verdict the run page handed over', async () => {
      const verdict = await verdictOf(page).innerText()
      await L.goSection(ctx, 'Results & reports')
      assert.equal(await verdictOf(page).innerText(), verdict)
      // template-e2e 46: kept for the workbook's About "Verdict" row, checked after the export below.
      ctx.guidedVerdict = await page.getByTestId('hub-results-verdict').count() ? verdict.trim() : null
    })
    await L.gap(ctx, '08', 'Results show "Assumptions behind this result" listing each defaulted input as Assumed', async () => {
      assert.match(await panelText(ctx), /Assumptions behind this result[\s\S]*Assumed/)
    })
    await L.step(ctx, 'report: Download report (.docx) delivers a file', async () => {
      const [download] = await Promise.all([
        page.waitForEvent('download', { timeout: 60000 }),
        page.getByRole('button', { name: /Download report/ }).first().click(),
      ])
      assert.match(download.suggestedFilename(), /\.docx$/)
    })
    // The chooser lives in the Expert sidebar: go there for the export, then back to Guided for the hand-off below.
    const workbookStarted = Date.now()
    await L.chooseMode(ctx, 'Expert')
    await L.step(ctx, 'Export > Results workbook (Excel) after a Guided study delivers an .xlsx with content', async () => {
      const item = page.getByRole('button', { name: 'Export…', exact: true }).first()
      if (!(await item.isVisible())) await page.getByTestId('sidebar-project-menu').click()
      await item.click()
      await page.getByText('Results workbook (Excel)', { exact: true }).click()
      // The listing probes every result view first; it ends on the run note or, with no solve, on the empty tabs.
      await page.locator('[data-testid="workbook-run"], :text("No results for this view in this solve")').first().waitFor({ timeout: 60000 })
      assert.ok(await page.getByTestId('workbook-run').count(), 'the chooser holds no run: nothing to export')
      const [download] = await Promise.all([
        page.waitForEvent('download', { timeout: 60000 }),
        page.getByRole('button', { name: 'Download File', exact: true }).click(),
      ])
      assert.match(download.suggestedFilename(), /\.xlsx$/)
      const file = path.join(out, `${t.id}-${mode}-workbook.xlsx`)
      await download.saveAs(file)
      const bytes = await fs.readFile(file)
      assert.ok(bytes.length > 1000, `workbook is only ${bytes.length} bytes`)
      // Open the file: a zip that is not a workbook (a .docx, an error page) fails. The sheets the export promises
      // are "About" and "Overview" first (pypsa-gui/backend/services/results_workbook/__init__.py, test_results_workbook_scenarios.py).
      const zip = await JSZip.loadAsync(bytes)
      assert.ok(zip.file('xl/workbook.xml'), 'workbook has no xl/workbook.xml')
      const sheets = [...(await zip.file('xl/workbook.xml').async('string')).matchAll(/<sheet [^>]*name="([^"]+)"/g)].map(m => m[1])
      assert.deepEqual(sheets.slice(0, 2), ['About', 'Overview'], `first sheets are ${sheets.slice(0, 2)}`)
      // template-e2e 46: About's Verdict row is the lead of the Guided verdict, and the Expert header names the run.
      if (ctx.guidedVerdict) {
        // About is the first sheet; its text sits in sharedStrings or, in a streamed workbook, inline in the sheet.
        const xml = (await Promise.all(['xl/sharedStrings.xml', 'xl/worksheets/sheet1.xml']
          .map(name => zip.file(name)?.async('string') ?? ''))).join('')
        const strings = [...xml.matchAll(/<t[^>]*>([^<]*)<\/t>/g)]
          .map(m => m[1].replace(/&#(\d+);/g, (_, code) => String.fromCodePoint(Number(code))).replace(/&lt;/g, '<')
            .replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&amp;/g, '&'))
        assert.ok(strings.includes('Verdict'), 'About has no Verdict row')
        const lead = strings.find(t => t.length > 8 && ctx.guidedVerdict.startsWith(t))
        assert.ok(lead, `no About string opens the Guided verdict ${JSON.stringify(ctx.guidedVerdict.slice(0, 80))}`)
        assert.match(await page.getByTestId('header-run').innerText(), /Run of \d{1,2} \w{3}, \d\d:\d\d/, 'the Expert header does not name the run')
      }
    })
    // Excel input workbook (S3): the same chooser gives the project as last saved, with its About sheet.
    const inputStarted = Date.now()
    await L.step(ctx, 'export: Input workbook (Excel) delivers the saved project as an .xlsx with an About sheet', async () => {
      await page.getByText('Input workbook (Excel)', { exact: true }).click()
      await page.getByTestId('input-workbook-note').waitFor()
      const [download] = await Promise.all([
        page.waitForEvent('download', { timeout: 60000 }),
        page.getByRole('button', { name: 'Download File', exact: true }).click(),
      ])
      assert.match(download.suggestedFilename(), /\.xlsx$/)
      const file = path.join(out, `${t.id}-${mode}-input-workbook.xlsx`)
      await download.saveAs(file)
      ctx.inputWorkbookFile = file
      const zip = await JSZip.loadAsync(await fs.readFile(file))
      const sheets = [...(await zip.file('xl/workbook.xml').async('string')).matchAll(/<sheet [^>]*name="([^"]+)"/g)].map(m => m[1])
      assert.ok(sheets.includes('About') && sheets.includes('Nodes'), `input workbook sheets are ${sheets}`)
    })
    ctx.added.inputWorkbookS = Math.round((Date.now() - inputStarted) / 100) / 10  // CI-PACE: seconds this slice adds
    // Exports is a Results tab now (Hand-off), with no Cancel of its own: switching to Guided leaves it.
    await L.chooseMode(ctx, 'Guided')
    ctx.added.workbookS = Math.round((Date.now() - workbookStarted) / 100) / 10  // CI-PACE: seconds this slice adds
    await L.step(ctx, 'hand-off: Improve opens after a result and offers the risk check', async () => {
      await L.ensurePanel(ctx)
      const improve = page.getByTestId('hub-rail-step-improve')
      assert.ok(await improve.isEnabled(), 'Improve stays disabled after a result')
      await improve.click()
      await page.getByRole('button', { name: /Check risks \(FMEA\)/ }).first().waitFor()
      assert.match(await panelText(ctx), /Check what happens when equipment fails/)
    })

    if (isShortSkip(mode, STEP_DECIDE)) L.skip(ctx, STEP_DECIDE, shortSkipReason(STEP_DECIDE))
    if (!isShortSkip(mode, STEP_DECIDE)) {
      if (t.goal) {
        await L.step(ctx, 'decide: save a goal of 2 h/yr in section 8', async () => {
          await L.goSection(ctx, 'Scenarios & optimisation')
          await saveGoalInCard(page, 'hub', '2')
          await showsGoal(page, 'hub', '2')  // the old place follows the card
        })
        await runStudy(ctx, t, 'second run')
        await L.step(ctx, 'hand-off: the new verdict reflects the saved goal', async () => {
          await page.getByText(/(^|[^\d.])2 h\/yr|, for a goal of 2 h a year[.,]/).first().waitFor({ timeout: runTimeoutMs(t) })
        })
      }
      await L.step(ctx, 'Expert: the same project opens with its ten section blocks', async () => {
        await L.chooseMode(ctx, 'Expert')
        await page.locator('[data-testid^="flow-section-"]').first().waitFor()
        assert.ok(await page.locator('[data-testid^="flow-section-"]').count() === 10, 'Expert does not show ten flow sections')
      })
      if (t.goal) {
        await L.gap(ctx, '06', 'Expert shows the saved goal of 2 and Guided shows the same value', async () => {
          await page.locator('[data-testid="flow-section-scenarios"]').getByText('Grid study', { exact: true }).first().click({ timeout: UI_WAIT_MS })
          assert.match(await page.locator('body').innerText(), /(allowed shortfall|LOLE|reliability goal)[^\n]{0,80}\b2\b/i)
          await L.chooseMode(ctx, 'Guided')
          await L.goSection(ctx, 'Scenarios & optimisation')
          assert.equal(await shownGoal(page, 'hub'), '2')
        })
      }
      if (!t.goal) L.skip(ctx, 'Expert-edit parity', 'template asks for no reliability goal')
      if (t.goal) {
        await L.step(ctx, 'parity: a goal edited in Expert (Solver settings) reads the same in Guided section 8 after a reload', async () => {
          await L.chooseMode(ctx, 'Guided')  // an open gap 06 leaves the journey in Expert
          await L.goSection(ctx, 'Scenarios & optimisation')
          const before = await shownGoal(page, 'hub')
          assert.notEqual(before, '3', 'the parity value 3 is already the saved goal')
          await L.chooseMode(ctx, 'Expert')
          // The sidebar settles after the mode switch: open the panel again if the first click is lost.
          const network = page.getByRole('button', { name: 'Network', exact: true })
          for (let attempt = 0; attempt < 3 && !(await network.isVisible()); attempt++) {
            await page.getByText(/^Solver settings$/i).locator('visible=true').first().click()
            await network.waitFor({ timeout: 4000 }).catch(() => {})
          }
          await network.click()
          // Expert's old place links to the same card; it waits on the write itself, not on "saved" text.
          await saveGoalInCard(page, 'solver', '3')
          // The card's save changes the open session; Save project writes it to the server.
          const projectSaved = page.waitForResponse(r => r.request().method() === 'POST'
            && /^\/api\/projects\/[^/]+$/.test(new URL(r.url()).pathname), { timeout: 30000 })
          const saveProject = page.getByRole('button', { name: 'Save project' })
          await saveProject.click()
          assert.ok((await projectSaved).ok(), 'Save project did not write the project')
          // The save finishes after its follow-up writes (layout, sites); the button is disabled until then.
          await page.waitForFunction(() => !document.querySelector('button[aria-label="Save project"]')?.disabled, null, { timeout: 30000 })
          // A reload: the value must come from the server, not from state the two modes share in the client.
          await page.reload()
          await L.chooseMode(ctx, 'Guided')
          await L.goSection(ctx, 'Scenarios & optimisation')
          await showsGoal(page, 'hub', '3')
          // The goal stays at 3 afterwards: it is the last step of the journey.
        })
      }
    }
    // CI browser checks for the four journeys that had none (template-e2e 31): scheduled full mode only, on one
    // template (the data-centre hub, which has the campus grid study and the business-case preset).
    if (t.id === 'eh_datacenter' && isShortSkip(mode, STEP_EXTRA_JOURNEYS)) L.skip(ctx, STEP_EXTRA_JOURNEYS, shortSkipReason(STEP_EXTRA_JOURNEYS))
    if (t.id === 'eh_datacenter' && !isShortSkip(mode, STEP_EXTRA_JOURNEYS)) await extraJourneys(ctx, t, name)
    assert.equal(ctx.problems.length, 0, `page errors: ${ctx.problems.slice(0, 2).join(' | ')}`)
    return ctx
  } catch (error) {
    ctx.failed = L.errorText(error)
    if (!ctx.steps.some(s => !s.ok)) {
      // It failed between two steps (a reset, a mode switch): no step names it, so say where and what was on the page.
      ctx.failed = `after "${ctx.at}": ${ctx.failed} | ${await L.pageState(ctx)}`
      await L.shot(ctx, 'FAIL-between-steps')
    }
    return ctx
  } finally {
    await L.report(ctx)
    await page.close()
  }
}

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true })
  const first = await context.newPage()
  await L.signIn(context, first, base, credentials)
  await first.close()
  for (const t of selected) {
    const ctx = await journey(t)
    results.push(ctx)
    const ok = !ctx.failed && !ctx.unexpected.length
    console.log(`${ok ? 'PASS' : 'FAIL'} ${t.id} (${mode}) run ${ctx.runSeconds ?? '-'}s steps ${ctx.steps.filter(s => s.ok && !s.xfail).length}/${ctx.steps.filter(s => !s.xfail).length}`
      + `, expected-fail gaps: ${ctx.xfails.map(x => x.id).join(',') || 'none'}`)
    for (const k of ctx.skips) console.log(`   - skipped ${k.what}: ${k.why}`)
    if (ctx.added.workbookS !== undefined) console.log(`   workbook slice ${ctx.added.workbookS}s`)
    for (const s of ctx.steps.filter(s => !s.ok)) console.log(`   x ${s.name}: ${s.error}`)
    if (ctx.failed && !ctx.steps.some(s => !s.ok)) console.log(`   x ${ctx.failed}`)
  }
} finally {
  await browser.close()
  await L.stopBackend(child)
  await keepLog()
}
const bad = results.filter(c => c.failed || c.unexpected.length)
console.log(`${results.length - bad.length}/${results.length} template journeys passed; artifacts in ${out}`)
process.exit(bad.length ? 1 : 0)
