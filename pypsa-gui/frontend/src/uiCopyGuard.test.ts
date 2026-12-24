// UI copy guard: the words the user reads carry no internal ids and no raw
// model names. The UX reviewer blocked on the ids by hand on #442, #496 and
// #509; RAW-NAMES-1 (expert-catalogue spec §7.2, template-e2e gap 05) adds the
// model names, template component ids and Library ids.
//
// It scans the source, not a rendered tree: every JSX text, every copy
// attribute (title, aria-label, placeholder, ...) and every string literal of
// two or more words in every .ts/.tsx file under src/, except the test files
// and fixtures listed in EXCLUDED. Words that look like an id but are intended,
// or are waiting on a slice, are rows of uiCopyGuard.allow.json (shrink-only).
import fs from 'node:fs'
import path from 'node:path'
import ts from 'typescript'
import { createElement } from 'react'
import { cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { StepPeriodEconomics } from './pages/modelHorizon/StepPeriodEconomics'
import CampusFileForm from './pages/CampusFileForm'
import { escapeRe, NAME_EDGE, NAME_END, snakeNameRule, word } from './catalogue/modelNameRule'

const SRC = path.resolve(__dirname)
const REPO = path.resolve(SRC, '../../..')
const BACKEND = path.resolve(SRC, '../../backend')

/**
 * The only files under src/ the guard does not read: tests, fixtures and
 * test helpers. `*` matches within a directory, `**` across them. Pinned:
 * adding a glob widens what reaches the user unchecked.
 */
export const EXCLUDED = [
  '**/*.test.ts',
  '**/*.test.tsx',
  '**/__fixtures__/**',
  'test/**',
  'test-utils/**',
  'catalogue/guideFixture.ts',
  'catalogue/testEntries.ts',
  'components/runMonitor/runFixtures.ts',
  'pages/hubDesign/testFixtures.ts',
]

/** JSX attributes whose value is copy the user reads. */
const COPY_ATTRS = new Set([
  'title', 'aria-label', 'aria-description', 'placeholder', 'alt', 'label',
  'tooltip', 'helperText', 'description', 'heading', 'text', 'message',
  // A card's meta line (CardShell, "100 MW · gas").
  'meta', 'subtitle',
])

/** What must not reach the user. Each pattern is one kind of internal id. */
const RULES: { name: string; re: RegExp }[] = [
  { name: 'section sign (§)', re: /§/ },
  { name: 'workstream id (W3a)', re: /\bW\d+[a-z]?\b/ },
  { name: 'question id (Q17)', re: /\bQ\d+\b/ },
  { name: 'ticket id (LC-12, DC-05, GS-2)', re: /\b(?:LC-\d+|DC-?\d+|GS-)/ },
  // The breadcrumb separator is U+203A. A plain U+003E between words is
  // not; a comparison ("> 0", ">=") and an arrow (U+2192) are fine.
  { name: 'plain ">" as a breadcrumb separator', re: /\S > (?![\d=])\S/ },
  {
    name: 'raw PyPSA class path (Link ›)',
    re: /\b(?:Generator|Link|Store|StorageUnit|Line|Transformer|Bus|Load)\s?(?:›|>)/,
  },
  // "MC" for marginal cost (spec §7.2): in a data line ("· MC 40 €/MWh") or a
  // "Gen MC" column. Elsewhere "MC" is the Monte Carlo study ("MC seed", "MC LOLE").
  { name: 'abbreviated model name (MC, marginal cost)', re: /(?:·\s*|\bGen )MC\b/ },
]

// ---------------------------------------------------------------------------
// The names that must not reach the user (RAW-NAMES-1). Each source fails with
// a message naming its file when it is missing or its shape changed, and must
// load more names than its floor, so the rule cannot pass by reading nothing.
// ---------------------------------------------------------------------------

const MODEL_NAMES_FILE = 'catalogue/modelNames.generated.json'
const TEMPLATES_DIR = 'project_templates'
const LIBRARY_SOURCES = [
  'project_templates/*/price_series/meta.json → series[].name',
  'services/library/defaults_pack/versions/*/tariffs.json → tariffs[].tariff.id',
  'services/library/common_items/*/*.json → payload.id',
]
export const FLOORS = { modelNames: 100, snakeModelNames: 80, templateIds: 35, libraryIds: 8 }

function readJson(file: string): unknown {
  if (!fs.existsSync(file)) throw new Error(`copy guard: ${path.relative(REPO, file)} is missing`)
  return JSON.parse(fs.readFileSync(file, 'utf8'))
}

/** Every model name of the Parameter catalogue: class → {model_name: plain name}. */
export function modelNames(): string[] {
  const data = readJson(path.join(SRC, MODEL_NAMES_FILE))
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    throw new Error(`copy guard: ${MODEL_NAMES_FILE} is no longer an object of class → {model_name: plain name}`)
  }
  const names = new Set<string>()
  for (const [cls, byName] of Object.entries(data as Record<string, unknown>)) {
    if (cls === OUTPUT_SCOPE) continue // solver output names: see outputNames()
    if (!byName || typeof byName !== 'object') throw new Error(`copy guard: ${MODEL_NAMES_FILE} class "${cls}" holds no name map`)
    for (const n of Object.keys(byName)) names.add(n)
  }
  return [...names].sort()
}

/** The scope `modelNames.generated.json` holds solver output names under (EC06-GEN-1). */
export const OUTPUT_SCOPE = 'Output'
/** Surfaces already held to the output-name rule; the other Results panels follow (issue 06). */
export const OUTPUT_SURFACES = [
  'pages/CompareView.tsx',
  'components/SiteOverlay.tsx',
  'pages/results/BranchLoading.tsx',
  'pages/results/Curtailment.tsx',
  'pages/results/Dispatch.tsx',
  'pages/results/Economics.tsx',
  'pages/results/ReserveMarginPanel.tsx',
  'pages/results/StorageCycling.tsx',
  'pages/TimeSeriesManager.tsx',
]

/** Solver output names (`p_nom_opt`): result columns, not inputs. */
export function outputNames(): string[] {
  const data = readJson(path.join(SRC, MODEL_NAMES_FILE)) as Record<string, Record<string, string> | undefined>
  const names = Object.keys(data[OUTPUT_SCOPE] ?? {})
  if (!names.length) throw new Error(`copy guard: ${MODEL_NAMES_FILE} holds no "${OUTPUT_SCOPE}" scope`)
  return names.sort()
}

/**
 * Template component ids with an underscore: the names `n.add("Class", "<id>")`
 * gives in the backend's template builders. A one-word id ("grid", "battery")
 * is a plain word in copy and is left alone.
 */
export function templateIds(): string[] {
  const dir = path.join(BACKEND, TEMPLATES_DIR)
  if (!fs.existsSync(dir)) throw new Error(`copy guard: backend/${TEMPLATES_DIR} is missing`)
  const ids = new Set<string>()
  for (const f of fs.readdirSync(dir).filter((f) => f.endsWith('.py'))) {
    const text = fs.readFileSync(path.join(dir, f), 'utf8')
    for (const m of text.matchAll(/\.add\(\s*"[A-Z]\w*",\s*"([a-z][a-z0-9]*_[a-z0-9_]*)"/g)) ids.add(m[1])
  }
  return [...ids].sort()
}

/** Library item ids: price series names and tariff ids the Library ships. */
export function libraryIds(): string[] {
  const ids = new Set<string>()
  const need = (v: unknown, where: string): string => {
    if (typeof v !== 'string' || !v) throw new Error(`copy guard: ${where} has no id (renamed key?)`)
    return v
  }
  const tpl = path.join(BACKEND, 'project_templates')
  for (const t of fs.readdirSync(tpl)) {
    const meta = path.join(tpl, t, 'price_series', 'meta.json')
    if (!fs.existsSync(meta)) continue
    const series = (readJson(meta) as { series?: { name?: unknown }[] }).series
    if (!Array.isArray(series)) throw new Error(`copy guard: backend/project_templates/${t}/price_series/meta.json has no "series" list`)
    for (const s of series) ids.add(need(s.name, `backend/project_templates/${t}/price_series/meta.json series[].name`))
  }
  const versions = path.join(BACKEND, 'services/library/defaults_pack/versions')
  for (const v of fs.readdirSync(versions)) {
    const file = path.join(versions, v, 'tariffs.json')
    if (!fs.existsSync(file)) continue
    const tariffs = (readJson(file) as { tariffs?: { tariff?: { id?: unknown } }[] }).tariffs
    if (!Array.isArray(tariffs)) throw new Error(`copy guard: defaults pack ${v}/tariffs.json has no "tariffs" list`)
    for (const t of tariffs) ids.add(need(t.tariff?.id, `defaults pack ${v}/tariffs.json tariffs[].tariff.id`))
  }
  const common = path.join(BACKEND, 'services/library/common_items')
  for (const kind of fs.readdirSync(common)) {
    for (const f of fs.readdirSync(path.join(common, kind)).filter((f) => f.endsWith('.json'))) {
      const item = readJson(path.join(common, kind, f)) as { payload?: { id?: unknown } }
      ids.add(need(item.payload?.id, `services/library/common_items/${kind}/${f} payload.id`))
    }
  }
  return [...ids].sort()
}

/** Name rules, built from the three sources above. */
export function nameRules(names = { model: modelNames(), template: templateIds(), library: libraryIds() }) {
  const short = names.model.filter((n) => !n.includes('_'))
  const edge = NAME_EDGE
  const end = NAME_END
  return {
    // A snake_case model name anywhere, as a whole word: the display replacement's rule too.
    snake: snakeNameRule(names.model),
    // A short model name ("x", "bus") only quoted or as `name=`; inside <code> see shortInCode.
    // An HTML attribute (`x="4"`, `data-bus-name="`) or a CSS selector (`[type=hidden]`) is markup, not copy.
    short: new RegExp(`(?:["'\`“‘](?:${word(short)})["'\`”’])|(?<![A-Za-z0-9_[-])(?:${word(short)})=(?!["'])`),
    shortInCode: new RegExp(`${edge}(?:${word(short)})${end}`),
    // A template component id, also with a stage year ("bess_new_2027").
    template: new RegExp(`${edge}(?:${word(names.template)})(?:_\\d{4})?${end}`),
    library: new RegExp(`(?<![A-Za-z0-9_-])(?:${word(names.library)})(?![A-Za-z0-9_-])`),
  }
}

// ---------------------------------------------------------------------------
// The scan.
// ---------------------------------------------------------------------------

function globToRe(glob: string): RegExp {
  const braces = glob.replace(/\{([^}]+)\}/g, (_, alts: string) => `(${alts.split(',').map(escapeRe).join('|')})`)
  const body = braces
    .split(/(\*\*\/|\/\*\*$|\*|\(.*?\))/)
    .map((part) => {
      if (part === '**/') return '(?:.*/)?'
      if (part === '/**') return '/.*'
      if (part === '*') return '[^/]*'
      if (part.startsWith('(') && part.endsWith(')')) return part
      return escapeRe(part)
    })
    .join('')
  return new RegExp(`^${body}$`)
}

function sourceFiles(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) return e.name === 'node_modules' ? [] : sourceFiles(p)
    return /\.tsx?$/.test(e.name) ? [p] : []
  })
}

/** Every file the guard reads, relative to src/ with forward slashes. */
export function scannedFiles(): string[] {
  const excluded = EXCLUDED.map(globToRe)
  return sourceFiles(SRC)
    .map((f) => path.relative(SRC, f).split(path.sep).join('/'))
    .filter((rel) => !excluded.some((re) => re.test(rel)))
    .sort()
}

/** The user-facing strings of one file, with the line each starts on. */
export function copyStrings(file: string, text: string): { line: number; text: string; inCode: boolean }[] {
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  const out: { line: number; text: string; inCode: boolean }[] = []
  const inCode = (node: ts.Node): boolean => {
    for (let p: ts.Node | undefined = node.parent; p; p = p.parent) {
      if (ts.isJsxElement(p)) return p.openingElement.tagName.getText(sf) === 'code'
    }
    return false
  }
  const add = (node: ts.Node, value: string) => {
    if (value.trim()) out.push({ line: sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1, text: value, inCode: inCode(node) })
  }
  const inImportOrType = (node: ts.Node): boolean => {
    for (let p: ts.Node | undefined = node.parent; p; p = p.parent) {
      if (ts.isImportDeclaration(p) || ts.isExportDeclaration(p) || ts.isLiteralTypeNode(p)) return true
      if (ts.isJsxAttribute(p)) return !COPY_ATTRS.has(p.name.getText(sf))
    }
    return false
  }
  const visit = (node: ts.Node) => {
    if (ts.isJsxText(node)) add(node, node.text)
    else if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      const attr = ts.isJsxAttribute(node.parent) ? node.parent.name.getText(sf) : null
      const isCopy = attr !== null ? COPY_ATTRS.has(attr) : /\s/.test(node.text.trim()) && !inImportOrType(node)
      if (isCopy) add(node, node.text)
    } else if (ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) {
      if (/\s/.test(node.text.trim()) && !inImportOrType(node)) add(node, node.text)
    }
    ts.forEachChild(node, visit)
  }
  visit(sf)
  return out
}

/** One row of uiCopyGuard.allow.json. */
export type AllowRow = { file: string; text: string; surface: string; reason: string; fix: string }

export const ALLOW: AllowRow[] = JSON.parse(fs.readFileSync(path.join(SRC, 'uiCopyGuard.allow.json'), 'utf8'))

let cachedRules: ReturnType<typeof nameRules> | null = null
const rules = () => (cachedRules ??= nameRules())

export function findings(file: string, text: string, allow: AllowRow[] = ALLOW, names = rules()): string[] {
  const hits: string[] = []
  if (OUTPUT_SURFACES.includes(file)) names = { ...names, snake: snakeNameRule([...outputNames(), ...modelNames()]) }
  const nameChecks: { name: string; re: RegExp; codeOnly?: boolean }[] = [
    { name: 'model name', re: names.snake },
    { name: 'model name (quoted or name=)', re: names.short },
    { name: 'model name (in <code>)', re: names.shortInCode, codeOnly: true },
    { name: 'template component id', re: names.template },
    { name: 'Library id', re: names.library },
  ]
  for (const s of copyStrings(file, text)) {
    const scrubbed = allow.filter((a) => a.file === file).reduce((t, a) => t.split(a.text).join(''), s.text)
    for (const rule of [...RULES, ...nameChecks]) {
      if ('codeOnly' in rule && rule.codeOnly && !s.inCode) continue
      const m = rule.re.exec(scrubbed)
      if (m) hits.push(`${file}:${s.line}  ${rule.name}: "${m[0]}" in "${s.text.trim().slice(0, 80)}"`)
    }
  }
  return hits
}

const read = (rel: string) => fs.readFileSync(path.join(SRC, rel), 'utf8')

/**
 * The allow rows, pinned as an exact key set. A new row needs this list
 * changed too, in review; a row removed from the JSON is removed here.
 */
const PINNED_ALLOW_KEYS: string[] = []

describe('UI copy guard: what it reads', () => {
  it('scans every .ts/.tsx under src/ except the pinned exclusions (exact set, against a filesystem walk)', () => {
    const walked = (fs.readdirSync(SRC, { recursive: true }) as string[])
      .map((f) => f.split(path.sep).join('/'))
      .filter((f) => /\.tsx?$/.test(f) && !f.startsWith('node_modules/'))
      .filter((f) => !/\.test\.tsx?$/.test(f))
      .filter((f) => !f.includes('/__fixtures__/') && !f.startsWith('test/') && !f.startsWith('test-utils/'))
      .filter((f) => !['catalogue/guideFixture.ts', 'catalogue/testEntries.ts',
        'components/runMonitor/runFixtures.ts', 'pages/hubDesign/testFixtures.ts'].includes(f))
      .sort()
    expect(scannedFiles()).toEqual(walked)
    expect(scannedFiles().length).toBeGreaterThan(600)
    // catalogue/ is read too (U1, E1); only its fixtures are not.
    expect(scannedFiles()).toContain('catalogue/GuideDrawer.tsx')
    expect(scannedFiles()).toContain('catalogue/searchIndex.ts')
  })

  it('pins the exclusions as an exact list of globs', () => {
    expect(EXCLUDED).toEqual([
      '**/*.test.ts', '**/*.test.tsx', '**/__fixtures__/**', 'test/**', 'test-utils/**',
      'catalogue/guideFixture.ts', 'catalogue/testEntries.ts',
      'components/runMonitor/runFixtures.ts', 'pages/hubDesign/testFixtures.ts',
    ])
  })

  it('loads each name source above its floor', () => {
    const model = modelNames()
    expect(model.length).toBeGreaterThan(FLOORS.modelNames)
    expect(model.filter((n) => n.includes('_')).length).toBeGreaterThan(FLOORS.snakeModelNames)
    expect(model).toEqual(expect.arrayContaining(['p_nom', 'p_nom_extendable', 'marginal_cost', 'x', 'bus']))
    const template = templateIds()
    expect(template.length).toBeGreaterThan(FLOORS.templateIds)
    expect(template).toEqual(expect.arrayContaining(['it_load', 'genset_new', 'bess_new', 'grid_import', 'dc_mv', 'site_transformer', 'hospital_load']))
    const library = libraryIds()
    expect(library.length).toBeGreaterThan(FLOORS.libraryIds)
    expect(library).toEqual(expect.arrayContaining(['ipp_da_base', 'ipp_da_cannibalised']))
    expect(LIBRARY_SOURCES).toHaveLength(3)
  })

  it('names the missing file when a source is gone', () => {
    expect(() => readJson(path.join(SRC, 'catalogue/nope.generated.json'))).toThrow(/catalogue\/nope\.generated\.json is missing/)
  })
})

describe('UI copy guard: the rules', () => {
  const names = nameRules({
    model: ['p_nom', 'p_nom_extendable', 'marginal_cost', 'x', 'bus'],
    template: ['genset_new', 'it_load'],
    library: ['ipp_da_base'],
  })
  const hits = (sample: string) => findings('sample.tsx', sample, [], names).map((h) => h.split('  ')[1].split(' in ')[0])

  it('finds each kind of internal id in a sample', () => {
    const sample = [
      'export const a = <p title="See §4">Ready for W3a</p>',
      'export const b = "Answer Q17 first"',
      'export const c = `Tracked as LC-12 today`',
      'export const d = <span>Link › grid</span>',
      'export const e = <span>Generator > wind</span>',
      'export const f = "Connection & grid > Link grid"',
    ].join('\n')
    expect(hits(sample)).toEqual([
      'section sign (§): "§"',
      'workstream id (W3a): "W3a"',
      'question id (Q17): "Q17"',
      'ticket id (LC-12, DC-05, GS-2): "LC-12"',
      'raw PyPSA class path (Link ›): "Link ›"',
      'plain ">" as a breadcrumb separator: "r > w"',
      'raw PyPSA class path (Link ›): "Generator >"',
      'plain ">" as a breadcrumb separator: "d > L"',
    ])
  })

  it('finds a model name in each copy channel: JSX text, every copy attribute, a template literal', () => {
    expect(hits('export const a = <p>Set p_nom_extendable first</p>')).toEqual(['model name: "p_nom_extendable"'])
    for (const attr of COPY_ATTRS) {
      expect(hits(`export const a = <p ${attr}="p_nom"/>`), attr).toEqual(['model name: "p_nom"'])
    }
    expect(hits('export const a = (v: number) => `Raise marginal_cost to ${v}`')).toEqual(['model name: "marginal_cost"'])
    expect(hits('export const a = "Sized by the optimiser as p_nom"')).toEqual(['model name: "p_nom"'])
  })

  it('finds a short model name only quoted, as name= or inside <code>', () => {
    expect(hits('export const a = "Set “bus” first"')).toEqual(['model name (quoted or name=): "“bus”"'])
    expect(hits('export const a = "Needs x=0.1 here"')).toEqual(['model name (quoted or name=): "x="'])
    expect(hits('export const a = <p>Set <code>x</code> first</p>')).toEqual(['model name (in <code>): "x"'])
    expect(hits('export const a = <p>Pick the bus it connects to, x or y</p>')).toEqual([])
  })

  it('finds template component ids (with a stage year) and Library ids', () => {
    expect(hits('export const a = "Size genset_new first"')).toEqual(['template component id: "genset_new"'])
    expect(hits('export const a = "Size genset_new_2027 first"')).toEqual(['template component id: "genset_new_2027"'])
    expect(hits('export const a = "Uses ipp_da_base v1"')).toEqual(['Library id: "ipp_da_base"'])
    expect(hits('export const a = `100 MW · MC ${3} €/MWh`')).toEqual(['abbreviated model name (MC, marginal cost): "· MC"'])
    expect(hits('export const a = <CardShell meta={`100 MW · MC ${3} €/MWh`} />')).toEqual(['abbreviated model name (MC, marginal cost): "· MC"'])
    expect(hits('export const a = <th>Gen MC</th>')).toEqual(['abbreviated model name (MC, marginal cost): "Gen MC"'])
  })

  it('leaves each ignored kind alone: imports, type literals, code attributes, one-word literals, identifiers, longer names', () => {
    const sample = [
      'import { Link } from "react-router-dom"',
      'import type { p_nom } from "./p_nom types"',
      'export const a = <Link to="/x" className="W3a Q17 p_nom" data-testid="hub-rail-step-W3a p_nom">Open</Link>',
      'const b: "Link" | "Bus" | "p_nom extendable" = "Bus"',
      'const c = a > b ? Link : Bus',
      'export const d = "Needs a price > 0 and a size >= 5"',
      'export const e = "Connection & grid › Link grid"',
      'export const f = "Grid → Link grid"',
      'export const g = { p_nom: 1, field: "p_nom", key: "marginal_cost" }',
      'export const h = "the p_nom_max limit"',
      'export const i = `<text x="${1}" y="4">`',
      'export const j = "input:not([type=hidden]), select"',
      'export const k = `<div data-bus-name="${1}" class="a b">`',
      'export const l = "MC draws per batch, the sequential MC and its MC LOLE"',
    ].join('\n')
    // "p_nom_max" is not in this sample's names, and "p_nom" inside it is not a whole word.
    expect(hits(sample)).toEqual([])
  })
})

describe('UI copy guard: the allowlist', () => {
  it('every row has a file, exact text, a surface, a reason and a fix that exists in the repo', () => {
    for (const row of ALLOW) {
      expect(Object.keys(row).sort(), JSON.stringify(row)).toEqual(['file', 'fix', 'reason', 'surface', 'text'])
      for (const k of ['file', 'text', 'surface', 'reason', 'fix'] as const) expect(row[k].trim(), `${k} of ${row.file}`).not.toBe('')
      expect(fs.existsSync(path.join(SRC, row.file)), row.file).toBe(true)
      expect(row.fix, `fix of ${row.file}`).toMatch(/^\.scratch\/[^/]+\/issues\/[^/]+\.md$/)
      expect(fs.existsSync(path.join(REPO, row.fix)), `fix of ${row.file}: ${row.fix}`).toBe(true)
      expect(row.surface, row.file).toMatch(/\b(Guided|Expert)\b/)
    }
  })

  it('the rows are the pinned key set', () => {
    expect(ALLOW.map((r) => `${r.file}|${r.text}`).sort()).toEqual([...PINNED_ALLOW_KEYS].sort())
  })

  it('no row is stale: each still hides a finding', () => {
    for (const row of ALLOW) {
      const text = read(row.file)
      const without = findings(row.file, text, ALLOW.filter((r) => r !== row))
      expect(without.length, `stale allow row ${row.file} "${row.text}"`).toBeGreaterThan(findings(row.file, text).length)
    }
  })

})

// The two whole-repo scans read every file under src/ and take ~4 s on a
// normal runner, close to vitest's 5 s default; a loaded CI runner went over it.
const WHOLE_SCAN_TIMEOUT_MS = 30_000

describe('UI copy guard: the scan', () => {
  it('the user-facing copy of every file has no internal ids and no raw names', () => {
    const hits = scannedFiles().flatMap((rel) => findings(rel, read(rel)))
    expect(hits).toEqual([])
  }, WHOLE_SCAN_TIMEOUT_MS)

  it('the two places that show a model name hold no model-name literal of their own', () => {
    for (const rel of ['catalogue/GuideDrawer.tsx', 'components/EquipmentTableImport.tsx']) {
      expect(ALLOW.filter((r) => r.file === rel)).toEqual([])
      expect(findings(rel, read(rel), [])).toEqual([])
    }
  })
})

// Copy rulings of docs/agents/review-ux.md that a source scan can decide: (aa)
// the two state labels, (al) a failed fetch never reads as "not run", (am) a
// missing step never reads as unreadable, (ao) "has not run" never sits beside a
// greyed control. Rulings that need judgement (is the next step the right one?)
// stay in review-ux.md.
const NOT_RUN_WORDS = /\bnot run yet\b|\bhas not run\b|\bhave not run\b/i

/** Copy findings for the (aa), (al), (am) rulings in one file's copy strings. */
export function rulingFindings(file: string, text: string): string[] {
  const out: string[] = []
  for (const c of copyStrings(file, text)) {
    const t = c.text.trim()
    const at = `${file}:${c.line}`
    // (aa) The labels are "Not run yet" (the study exists but has not run) and
    // "Not yet available" (a precondition is missing): no look-alike label.
    if (/^(?:Not run[:,.]|Not yet run\b|Not available yet\b)/.test(t)) {
      out.push(`${at}: (aa) "${t.slice(0, 40)}": the label is "Not run yet" or "Not yet available"`)
    }
    // (aa) "Not yet available" names a missing precondition, never a run that has not happened.
    if (/^Not yet available/.test(t) && NOT_RUN_WORDS.test(t)) {
      out.push(`${at}: (aa) "Not yet available" says the run has not run: use "Not run yet"`)
    }
    // (aa) "Not run yet" is for a study that exists, not for a missing input.
    if (/^Not run yet/.test(t) && /\b(?:is missing|are missing|no \w+ (?:has|have) been)\b/i.test(t)) {
      out.push(`${at}: (aa) "Not run yet" names a missing input: use "Not yet available"`)
    }
    // (al) A failed fetch never reads as not_run; (am) a missing step never reads as unreadable.
    if (/could not be read/i.test(t) && NOT_RUN_WORDS.test(t)) {
      out.push(`${at}: (al)/(am) one sentence says both "could not be read" and "has not run"`)
    }
  }
  return out
}

/** "Read failed" is the pill of the `read_failed` state alone: no copy writes the words itself, and the
 *  state's literal reason never says the run lacks the thing. */
export function readFailedMisuse(file: string, text: string): string[] {
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  const out: string[] = []
  const at = (line: number) => `${file}:${line}`
  if (file !== 'components/ResultState.tsx') {
    for (const c of copyStrings(file, text)) {
      if (/^Read failed\b/i.test(c.text.trim())) out.push(`${at(c.line)}: "Read failed" is only the read_failed pill`)
    }
  }
  const visit = (n: ts.Node) => {
    if (ts.isJsxAttributes(n)) {
      const value = (name: string) => n.properties.find((p): p is ts.JsxAttribute => ts.isJsxAttribute(p) && p.name.getText(sf) === name)
        ?.initializer?.getText(sf) ?? ''
      if (value('state') === '"read_failed"' && /not run|has not run|not in this run|for this run/i.test(value('reason'))) {
        out.push(`${at(sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1)}: a read_failed state says the run lacks it`)
      }
    }
    ts.forEachChild(n, visit)
  }
  visit(sf)
  return out
}

/** The only places that may name `read_failed` or `unavailable` for a read by hand: a server state that
 *  says "unreadable" (never a 409), and the one declared exception (it waits for #3037). Every other
 *  failed fetch takes `failedReadState(error)`, which keeps a 409 `unavailable`. */
const STORED_UNREADABLE = new Set([
  'pages/CampusControlStrategySection.tsx', 'pages/CampusIslandCutsSection.tsx', 'pages/CampusIslandGfmSection.tsx',
  'pages/results/ControlStudyTabs.tsx',
])
export function failedReadByHand(file: string, text: string): string[] {
  if (file === 'pages/CampusElectricalPanel.tsx') return []
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  const out: string[] = []
  const visit = (n: ts.Node) => {
    if (ts.isJsxAttributes(n)) {
      const value = (name: string) => n.properties.find((p): p is ts.JsxAttribute => ts.isJsxAttribute(p) && p.name.getText(sf) === name)
        ?.initializer?.getText(sf) ?? ''
      const state = value('state')
      const unread = /[Cc]ould not be read|UNAVAILABLE|UNREAD/.test(value('reason'))
      const byHand = state === '"unavailable"' || (state === '"read_failed"' && !STORED_UNREADABLE.has(file))
      if (unread && byHand) out.push(`${file}:${sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1}: take failedReadState(error)`)
    }
    ts.forEachChild(n, visit)
  }
  visit(sf)
  return out
}

/** (ao): the element holding "has not run" text, or its parent, holds no disabled control. */
export function disabledBesideNotRun(file: string, text: string): string[] {
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  const out: string[] = []
  const isDisabled = (n: ts.Node): boolean =>
    ts.isJsxAttribute(n) && /^(?:disabled|aria-disabled)$/.test(n.name.getText(sf)) &&
    !(n.initializer && ts.isJsxExpression(n.initializer) && n.initializer.expression?.kind === ts.SyntaxKind.FalseKeyword)
  const hasDisabled = (n: ts.Node): boolean => isDisabled(n) || ts.forEachChild(n, (c) => hasDisabled(c) || undefined) === true
  const visit = (n: ts.Node) => {
    if (ts.isJsxText(n) && /has not run/i.test(n.text)) {
      const el = n.parent
      const scope = ts.isJsxElement(el.parent) ? el.parent : el
      if (hasDisabled(scope)) {
        out.push(`${file}:${sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1}: (ao) "has not run" beside a disabled control: state the true state as text`)
      }
    }
    ts.forEachChild(n, visit)
  }
  visit(sf)
  return out
}

describe('UI copy guard: copy rulings (review-ux.md aa, al, am, ao)', () => {
  const jsx = (body: string) => `export const A = () => (${body})`
  it('(aa) finds a look-alike label and a mixed-up label', () => {
    expect(rulingFindings('a.tsx', jsx('<p>Not run: set the levels.</p>'))).toHaveLength(1)
    expect(rulingFindings('a.tsx', jsx('<p>Not yet run</p>'))).toHaveLength(1)
    expect(rulingFindings('a.tsx', jsx('<p>Not yet available: the study has not run yet.</p>'))).toHaveLength(1)
    expect(rulingFindings('a.tsx', jsx('<p>Not run yet: an input is missing.</p>'))).toHaveLength(1)
    expect(rulingFindings('a.tsx', jsx('<p>Not run yet: set the levels and run the study.</p>'))).toEqual([])
    expect(rulingFindings('a.tsx', jsx('<p>Not yet available: this run is from before the screen.</p>'))).toEqual([])
  })
  it('(al)/(am) finds "could not be read" beside "has not run"', () => {
    expect(rulingFindings('a.tsx', jsx('<p>The AC power flow has not run yet; it could not be read.</p>'))).toHaveLength(1)
    expect(rulingFindings('a.tsx', jsx('<p>The packet could not be read. Try again in a moment.</p>'))).toEqual([])
    expect(rulingFindings('a.tsx', jsx('<p>The AC power flow has not run yet. Run it, or show the LP dispatch.</p>'))).toEqual([])
  })
  it('"Read failed" stays with a failed read', () => {
    expect(readFailedMisuse('a.tsx', jsx('<StatePill state="not_run" label="Read failed" />'))).toHaveLength(1)
    expect(readFailedMisuse('a.tsx', jsx('<ResultState state="read_failed" reason="Not available for this run." />'))).toHaveLength(1)
    expect(readFailedMisuse('a.tsx', jsx('<ResultState state="read_failed" reason="The prices could not be read." />'))).toEqual([])
  })
  it('a failed read takes its state from the error, never a literal', () => {
    expect(failedReadByHand('a.tsx', jsx('<ResultState state="unavailable" reason="The prices could not be read." />'))).toHaveLength(1)
    expect(failedReadByHand('a.tsx', jsx('<ResultState state="read_failed" reason={UNAVAILABLE_REASON} />'))).toHaveLength(1)
    expect(failedReadByHand('a.tsx', jsx('<ResultState state={failedReadState(e)} reason="The prices could not be read." />'))).toEqual([])
    expect(failedReadByHand('pages/results/ControlStudyTabs.tsx', jsx('<ResultState state="read_failed" reason="It could not be read." />'))).toEqual([])
  })
  it('(ao) finds a disabled control beside "has not run"', () => {
    expect(disabledBesideNotRun('a.tsx', jsx('<p>The study has not run <button disabled>Run</button></p>'))).toHaveLength(1)
    expect(disabledBesideNotRun('a.tsx', jsx('<p>The study has not run <Btn disabled={busy}>Run</Btn></p>'))).toHaveLength(1)
    expect(disabledBesideNotRun('a.tsx', jsx('<p>The study has not run <button disabled={false}>Run</button></p>'))).toEqual([])
    expect(disabledBesideNotRun('a.tsx', jsx('<p>The optimisation is running… <button disabled>Run</button></p>'))).toEqual([])
  })
  it('the copy of every file follows the mechanical rulings', () => {
    const hits = scannedFiles().flatMap((rel) => [...rulingFindings(rel, read(rel)), ...disabledBesideNotRun(rel, read(rel)), ...readFailedMisuse(rel, read(rel)), ...failedReadByHand(rel, read(rel))])
    expect(hits).toEqual([])
  }, WHOLE_SCAN_TIMEOUT_MS)
})

describe('UI copy guard: solver output names (EC06-GEN-1)', () => {
  it('the generated file names the output columns CompareView and SiteOverlay talk about', () => {
    expect(outputNames()).toEqual(expect.arrayContaining(['p_nom_opt', 's_nom_opt', 'e_nom_opt']))
  })
  it('a raw output name in CompareView or SiteOverlay copy is a finding; a plain name is not', () => {
    for (const file of OUTPUT_SURFACES) {
      expect(findings(file, 'const a = <Section subtitle="Σ p_nom_opt × cost" />')).toHaveLength(1)
      expect(findings(file, 'const a = <Section subtitle="Optimised capacity × yearly capital cost" />')).toEqual([])
    }
  })
  it('both surfaces are scanned', () => {
    for (const file of OUTPUT_SURFACES) expect(scannedFiles()).toContain(file)
  })
})

// ---------------------------------------------------------------------------
// The rendered scan (template-e2e 53). The source scan above cannot see a name
// built at run time or text a component assembles; this one reads what a panel
// puts in the DOM: every text node and every copy attribute, run through the
// same rules by wrapping each string as a one-line source file.
// ---------------------------------------------------------------------------

const RENDERED_ATTRS = [...COPY_ATTRS]

/** The strings a rendered tree shows the user, with whether each sits inside <code>. */
export function renderedStrings(root: HTMLElement): { text: string; inCode: boolean }[] {
  const out: { text: string; inCode: boolean }[] = []
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT)
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeType === Node.TEXT_NODE) {
      const text = (n.textContent ?? '').trim()
      if (text) out.push({ text, inCode: !!(n.parentElement && n.parentElement.closest('code')) })
    } else {
      const el = n as HTMLElement
      for (const a of RENDERED_ATTRS) {
        const v = el.getAttribute(a)
        if (v && v.trim()) out.push({ text: v, inCode: false })
      }
      if (el.tagName === 'INPUT') {
        const v = (el as HTMLInputElement).placeholder
        if (v && !RENDERED_ATTRS.includes('placeholder')) out.push({ text: v, inCode: false })
      }
    }
  }
  return out
}

/** Findings for one rendered tree; the same rules as `findings`, applied to the DOM strings. */
export function renderedFindings(root: HTMLElement, allow: AllowRow[] = [], names = rules()): string[] {
  const hits = new Set<string>()
  for (const s of renderedStrings(root)) {
    // A ". " lead makes every string a two-word literal, which the scan reads as copy.
    const lit = JSON.stringify(`. ${s.text}`)
    const src = s.inCode ? `export const a = <code>{${lit}}</code>` : `export const a = ${lit}`
    for (const h of findings('rendered.tsx', src, allow, names)) hits.add(h.replace(/^rendered\.tsx:\d+ {2}/, '').replace(/ in ".*$/, ` in "${s.text.trim().slice(0, 80)}"`))
  }
  return [...hits]
}

describe('UI copy guard: the rendered scan', () => {
  afterEach(() => cleanup())
  const noop = () => {}
  const props = {
    periods: [2026, 2030], periodWeightings: [{ years: 4, objective: 4 }, { years: 5, objective: 5 }],
    noPeriodsFallback: null, refPeriod: 2026, autoDiscountOn: true, discountRate: 0.05, inflationRate: 0.02,
    bulkYears: '', onBulkYearsChange: noop, onApplyBulkYears: noop, applyBulkYearsPending: false,
    bulkObjective: '', onBulkObjectiveChange: noop, onApplyBulkObjective: noop, applyBulkObjectivePending: false,
    autoDiscountChecked: true, onAutoDiscountChange: noop, onPeriodColChange: noop, updatePeriodColPending: false,
    loadCarriers: [{ key: 'AC', label: 'Electricity' }], loadScalersByCarrier: {}, legacyLoadScalers: {},
    onLoadScalerChange: noop, loadScalerPending: false, loadGrowthPctPerYear: {}, loadGrowthBaseYear: 2026,
    loadScalersDerived: {}, onLoadGrowthChange: noop, onLoadGrowthBaseYearChange: noop, loadGrowthPending: false,
    loadGrowthError: null, capexBudgetPerPeriod: {}, onCapexBudgetChange: noop, capexBudgetPending: false,
  }

  it('a raw name in a rendered text node, attribute or <code> is a finding; plain words are not', () => {
    const el = document.createElement('div')
    el.innerHTML = '<p title="Set p_nom first">Plain words</p><code>carrier</code><span>Run the study</span>'
    const hit = renderedFindings(el, [], nameRules({ model: ['p_nom', 'carrier'], template: ['it_load'], library: ['ipp_da_base'] }))
    expect(hit).toEqual(['model name: "p_nom" in "Set p_nom first"', 'model name (in <code>): "carrier" in "carrier"'])
  })

  it('the Campus file form renders plain words for a file with a connection point, buses and tagged numbers', () => {
    const tree = { campus: { f_hz: 50, pcc: { bus: 'PCC', vn_kv: 110, sk_min_mva: { value: 1500, source: 'datasheet' } }, buses: [{ name: 'MV', vn_kv: 20 }] } }
    const { container } = render(createElement(CampusFileForm, { tree, onSet: () => {}, onRemove: () => {} }))
    expect(renderedStrings(container).length).toBeGreaterThan(8)
    expect(renderedFindings(container)).toEqual([])
  })

  it('the Period economics panel renders no raw name, id or ticket number', () => {
    const { container } = render(createElement(StepPeriodEconomics, props))
    expect(renderedStrings(container).length).toBeGreaterThan(10)
    expect(renderedFindings(container)).toEqual([])
  })
})
