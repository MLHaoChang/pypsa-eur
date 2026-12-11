// A `text-*` class whose suffix is neither a colour token (--color-* in
// index.css), a font-size token (--text-*) nor a Tailwind built-in compiles to
// nothing, so the text silently falls back to the inherited colour (UX 44:
// `text-err` rendered refusals grey). Fails on any such class in src/.
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = __dirname
const BUILTIN = new Set([
  'xs', 'sm', 'base', 'lg', 'xl', '2xl', '3xl', '4xl', '5xl', '6xl', '7xl', '8xl', '9xl',
  'left', 'center', 'right', 'justify', 'start', 'end',
  'wrap', 'nowrap', 'balance', 'pretty', 'ellipsis', 'clip',
  'current', 'inherit', 'transparent', 'white', 'black',
])

// index.css does not reset Tailwind's default palette, so text-red-600 compiles.
const DEFAULT_PALETTE = /^(slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-(50|[1-9]00|950)$/

// Not classes: CSS properties, the SVG text-anchor attribute and prose such as "text-based".
const NOT_A_CLASS = new Set(['rendering', 'decoration', 'decoration-style', 'anchor', 'like', 'based', 'colour'])

// Known undefined classes, left for the owners of those files (this PR's brief).
// Each entry is a ceiling: delete it when the class is fixed.
const KNOWN: Record<string, string[]> = {
  'components/AssistantModelSettings.tsx': ['warning'],
  'components/ChatAccess.tsx': ['warning'],
  'components/ProjectOpeningBanner.tsx': ['fg'],
  'components/gridReadiness/EnergizationTimeline.tsx': ['text-muted'],
  'pages/LocalSettings.tsx': ['ok', 'warning'],
  'pages/Results.tsx': ['foreground'],
  'pages/ScenariosPanel.tsx': ['ok'],
  'pages/economics/AssetCostsTable.tsx': ['warning'],
  'pages/hubDesign/cards/AssumptionsBehindResult.tsx': ['text-muted'],
}

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap(name => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.(tsx?|css)$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

export function definedSuffixes(css: string): Set<string> {
  const out = new Set(BUILTIN)
  for (const m of css.matchAll(/--(?:color|text)-([\w-]+)\s*:/g)) out.add(m[1])
  return out
}

/** `text-<suffix>` classes in a string literal or className, minus variants, opacity and arbitrary values. */
export function textClasses(text: string): string[] {
  return [...text.matchAll(/(?<![\w-])(?:[\w-]+:)*text-([a-z][\w-]*)(?:\/[\w.]+)?(?![\w-])/g)].map(m => m[1])
}

describe('every text-* class names a defined token', () => {
  it('extracts suffixes, skipping arbitrary values and opacity', () => {
    expect(textClasses('className="text-[11px] hover:text-danger/50 text-err md:text-(--x)"')).toEqual(['danger', 'err'])
  })

  it('has no text-* class that index.css does not define', () => {
    const defined = definedSuffixes(readFileSync(join(SRC, 'index.css'), 'utf8'))
    const offenders: string[] = []
    const stale: string[] = []
    for (const file of sources(SRC)) {
      const rel = relative(SRC, file)
      if (rel === 'index.css') continue
      const found = new Set(textClasses(readFileSync(file, 'utf8')))
      for (const s of found) {
        if (defined.has(s) || DEFAULT_PALETTE.test(s) || NOT_A_CLASS.has(s)) continue
        if (!(KNOWN[rel] ?? []).includes(s)) offenders.push(`${rel}: text-${s}`)
      }
      for (const s of KNOWN[rel] ?? []) if (!found.has(s)) stale.push(`${rel}: text-${s}`)
    }
    for (const rel of Object.keys(KNOWN)) if (!sources(SRC).some(f => relative(SRC, f) === rel)) stale.push(rel)
    expect(offenders, 'use a defined --color-* token (index.css), e.g. text-danger, text-warn, text-muted').toEqual([])
    expect(stale, 'fixed already: remove from KNOWN').toEqual([])
  })
})
