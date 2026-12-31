// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The parts that ui/ replaces. The number of files that import each may only
// fall; at 0 the part is deleted and its line goes. Lower a number when you
// rebuild a page.
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { expect, it } from 'vitest'

const SRC = join(__dirname, '..')
const MOST: Record<string, number> = {
  'components/Kpi': 11,
  'components/EmptyState': 9,
  'components/Skeleton': 20,
  'components/Dialog': 24,
  'components/ProvenanceChip': 4,
  'components/StatusBar': 1,
  'components/CardMeta': 2,
  'layout/properties/cardKit': 17,
  'pages/hubDesign/shared/': 12,
}

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap(name => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

const imports = sources(SRC).map(file => ({
  file,
  targets: [...readFileSync(file, 'utf8').matchAll(/(?:from|import)\s*\(?\s*['"](\.[^'"]+|@\/[^'"]+)['"]/g)]
    .map(m => relative(SRC, m[1].startsWith('@/') ? join(SRC, m[1].slice(2)) : resolve(dirname(file), m[1])).replace(/\.tsx?$/, '')),
}))

/** Files that import the part; for a folder, files outside it that import anything in it. */
function importers(part: string): string[] {
  const folder = part.endsWith('/')
  return imports
    .filter(({ file, targets }) => !(folder && relative(SRC, file).startsWith(part))
      && targets.some(t => (folder ? `${t}/`.startsWith(part) : t === part)))
    .map(({ file }) => relative(SRC, file))
}

it.each(Object.entries(MOST))('%s has at most %i users', (part, most) => {
  expect(existsSync(join(SRC, part.endsWith('/') ? part : `${part}.tsx`)), 'gone: delete its line').toBe(true)
  const found = importers(part)
  expect(found.length, `new users take the part from ui/:\n${found.join('\n')}`).toBeLessThanOrEqual(most)
})
