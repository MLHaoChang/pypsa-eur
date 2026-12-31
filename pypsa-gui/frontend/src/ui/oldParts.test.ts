// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The parts that ui/ replaces. The number of files that import each may only
// fall; at 0 the part is deleted and its line goes. Lower a number when you
// rebuild a page.
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { expect, it } from 'vitest'
import { sources } from '../test-utils/sources'

const SRC = join(__dirname, '..')
const MAX_USERS: Record<string, number> = {
  'components/Kpi': 11,
  'components/EmptyState': 9,
  'components/Skeleton': 20,
  'components/Dialog': 24,
  'components/ProvenanceChip': 4,
  'components/StatusBar': 1,
  'components/LoadingKey': 2,
  'components/CanvasEmptyState': 4,
  'components/CardMeta': 2,
  'layout/properties/cardKit': 17,
  'pages/hubDesign/shared/': 12,
}

/** Files that still use a text size of the old scale. */
const MAX_OLD_TEXT = 47

/** Parts of `ui/` built around an old part, whose code moves into them when its last page has gone. */
const BUILT_ON_OLD = ['ui/Dialog.tsx']

const imports = sources(SRC).filter(file => !BUILT_ON_OLD.includes(relative(SRC, file))).map(file => ({
  file,
  targets: [...readFileSync(file, 'utf8').matchAll(/(?:from|import)\s*\(?\s*['"](\.[^'"]+|@\/[^'"]+)['"]/g)]
    .map(m => relative(SRC, m[1].startsWith('@/') ? join(SRC, m[1].slice(2)) : resolve(dirname(file), m[1])).replace(/\.tsx?$/, '')),
}))

/** Files that import the part; for a folder, only those outside it. */
function importers(part: string): string[] {
  const folder = part.endsWith('/')
  return imports
    .filter(({ file, targets }) => !(folder && relative(SRC, file).startsWith(part))
      && targets.some(t => (folder ? `${t}/`.startsWith(part) : t === part)))
    .map(({ file }) => relative(SRC, file))
}

it.each(Object.entries(MAX_USERS))('%s has at most %i users', (part, most) => {
  expect(existsSync(join(SRC, part.endsWith('/') ? part : `${part}.tsx`)), 'gone: delete its line').toBe(true)
  const found = importers(part)
  expect(found.length, `new users take the part from ui/:\n${found.join('\n')}`).toBeLessThanOrEqual(most)
})

it('the old text sizes only go away', () => {
  const found = sources(SRC).filter(f => /\btext-(?:micro|small|body|lead|h[123])(?![\w-])/.test(readFileSync(f, 'utf8')))
  expect(found.length, 'new text takes a size from text-ui-*').toBeLessThanOrEqual(MAX_OLD_TEXT)
})
