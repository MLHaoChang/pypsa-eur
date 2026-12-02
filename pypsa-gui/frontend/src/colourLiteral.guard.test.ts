// THEME-LIGHT-1 (d): a raw colour literal (#hex, rgb(), rgba(), hsl(), hsla())
// in src/ outside the token file (index.css; public/brand.css is outside src)
// fails the build unless colourLiteral.allow.json names the file. A literal
// does not follow the light/dark toggle, so every other file reads a
// `var(--color-…)` / `var(--brand-…)` token, or on a canvas, map or 3D scene
// (which cannot read CSS variables) a themed pair from utils/themeColour.ts.
// The allowance is a per-file ceiling: a new literal raises the count and fails;
// a file that no longer has one must leave the list (a stale entry hides nothing).
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'
import allow from './colourLiteral.allow.json'

const SRC = __dirname
const TOKEN_FILES = new Set(['index.css'])
const LITERAL = /(?<!url\()#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])|\b(?:rgba?|hsla?)\(/g

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap(name => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.(tsx?|css)$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

/** Colour literals in code: comments do not count, and neither does a `url(#id)` reference. */
export function countLiterals(text: string): number {
  const code = text
    .replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' '))
    .replace(/(?<!:)\/\/.*$/gm, '')
  return (code.match(LITERAL) ?? []).length
}

const ALLOWED = allow as Record<string, { max: number; why: string }>

describe('no raw colour literals outside the token files', () => {
  it('counts hex, rgb and hsl literals but not comments or url(#id)', () => {
    expect(countLiterals("const a = '#d0021b'; // #fff\n/* rgba(0,0,0,1) */ x = 'rgba(1,2,3,.4)'")).toBe(2)
    expect(countLiterals('fill="url(#abc)" href="#top" // #123456')).toBe(0)
    expect(countLiterals('{ color: "#fff" }, hsl(0 0% 0%), `#${n}`')).toBe(2)
  })

  it('every file stays within its allowance', () => {
    const offenders: string[] = []
    const seen = new Set<string>()
    for (const file of sources(SRC)) {
      const rel = relative(SRC, file)
      if (TOKEN_FILES.has(rel)) continue
      const n = countLiterals(readFileSync(file, 'utf8'))
      const entry = ALLOWED[rel]
      if (entry) seen.add(rel)
      if (n > (entry?.max ?? 0)) offenders.push(`${rel}: ${n} literal(s), allowed ${entry?.max ?? 0}`)
    }
    expect(offenders, 'use a --color-* / --brand-* token, or themed() on a canvas; see colourLiteral.guard.test.ts').toEqual([])
    const stale = Object.keys(ALLOWED).filter(rel => !seen.has(rel))
    expect(stale, 'allowlist entry names a file that is gone').toEqual([])
  })

  it('an allowance is lowered when a file sheds literals', () => {
    const loose: string[] = []
    for (const [rel, { max, why }] of Object.entries(ALLOWED)) {
      const n = countLiterals(readFileSync(join(SRC, rel), 'utf8'))
      if (n < max) loose.push(`${rel}: ${n} literal(s), allowed ${max}`)
      if (n === 0) loose.push(`${rel}: no literal left, remove the entry`)
      if (why.trim().length < 12) loose.push(`${rel}: say why it stays literal`)
    }
    expect(loose).toEqual([])
  })
})
