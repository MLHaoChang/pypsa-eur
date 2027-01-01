// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { expect, it } from 'vitest'
import { sources } from '../test-utils/sources'

const src = join(__dirname, '..')
const files = sources(src).map(file => ({ file: relative(src, file), text: readFileSync(file, 'utf8') }))

// This inventory recognises the stated spellings. A reader such as Number(draft) is outside its scope.
it.each([
  ['native number inputs', /\btype\s*=\s*(?:"number"|'number')/g, 143, 60],
  ['page-local number readers', /\bparseFloat\s*\(|\bNumber\s*\(\s*e\.target\.value\s*\)/g, 116, 42],
] as const)('%s may only decrease', (_label, pattern, occurrences, fileCount) => {
  const found = files.flatMap(({ file, text }) => {
    const count = Array.from(text.matchAll(pattern)).length
    return count ? [{ file, count }] : []
  })
  const details = found.map(({ file, count }) => `${file} (${count})`).join('\n')
  expect(found.reduce((count, match) => count + match.count, 0), details).toBeLessThanOrEqual(occurrences)
  expect(found.length, details).toBeLessThanOrEqual(fileCount)
})
