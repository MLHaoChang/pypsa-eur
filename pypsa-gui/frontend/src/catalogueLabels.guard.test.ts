// No view under pages/hubDesign/ or layout/properties/ defines its own label for a
// catalogued model name (expert-catalogue spec §4.1, §10.1 "Mode parity"): the
// plain name comes from the catalogue (`CatalogueField`, `fieldWord`), so Guided and
// Expert can never name one entry two ways.
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'
import MODEL_NAMES from './catalogue/modelNames.generated.json'
import { snakeNames } from './catalogue/modelNameRule'

const SRC = __dirname
const ROOTS = ['pages/hubDesign', 'layout/properties']
// Snake_case names only: a bare English word ("efficiency") cannot be told from prose (as the raw-name guard).
const NAMES = new Set(snakeNames(Object.values(MODEL_NAMES as Record<string, Record<string, string>>).flatMap(Object.keys)))

function files(dir: string): string[] {
  return readdirSync(dir).flatMap(n => {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) return n === '__fixtures__' ? [] : files(p)
    return /\.tsx?$/.test(n) && !/\.test\.tsx?$/.test(n) ? [p] : []
  })
}

// `p_nom: 'Capacity'` (a word map), and `key: 'p_nom', label: 'Capacity'` (a field row).
const MAP_ENTRY = /(?:^|[\s{,([])['"]?([a-z][a-z0-9_]*)['"]?\s*:\s*['"`]([A-Z][^'"`\n]{0,80})['"`]/g
const FIELD_ROW = /\b(?:key|field|id)\s*[:=]\s*\{?\s*['"]([a-z][a-z0-9_]*)['"][^\n]{0,80}?\blabel\s*[:=]\s*\{?\s*['"`]([^'"`\n]+)['"`]/g

/** Every own label for a catalogued model name in `text`, as `line: name -> label`. */
function ownLabels(text: string): string[] {
  const out: string[] = []
  text.split('\n').forEach((line, i) => {
    if (/^\s*(\/\/|\*|\/\*)/.test(line)) return
    for (const re of [MAP_ENTRY, FIELD_ROW]) {
      for (const m of line.matchAll(re)) if (NAMES.has(m[1])) out.push(`${i + 1}: ${m[1]} -> ${m[2]}`)
    }
  })
  return out
}

describe('no own label for a catalogued model name (Guided cards, Expert panels)', () => {
  it('finds a word map and a field row, and leaves a catalogue read alone', () => {
    expect(ownLabels(`const W = {\n  p_nom_max: 'Maximum capacity',\n}`)).toEqual(['2: p_nom_max -> Maximum capacity'])
    expect(ownLabels(`{ key: 'marginal_cost', label: 'Marginal cost', type: 'number' }`))
      .toEqual(['1: marginal_cost -> Marginal cost'])
    expect(ownLabels(`{ key: 'marginal_cost', label: fieldWord('marginal_cost')! }`)).toEqual([])
    expect(ownLabels(`// p_nom_max: 'Maximum capacity'`)).toEqual([])
    expect(ownLabels(`{ connection_ramp: 'Connection ramp limit' }`)).toEqual([])
  })

  it('holds for every file under pages/hubDesign/ and layout/properties/', () => {
    const found = ROOTS.flatMap(r => files(join(SRC, r)))
      .flatMap(f => ownLabels(readFileSync(f, 'utf8')).map(hit => `${relative(SRC, f)}:${hit}`))
    expect(found).toEqual([])
  })
})
