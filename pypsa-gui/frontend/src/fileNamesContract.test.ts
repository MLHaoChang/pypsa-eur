// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { readdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

function listFiles(directory: string, prefix = ''): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap(entry => {
    const path = prefix + entry.name
    return entry.isDirectory()
      ? listFiles(join(directory, entry.name), path + '/')
      : [path]
  })
}

function findCaseCollisions(paths: readonly string[]): string[] {
  const collisions = new Set<string>()
  const withoutExtension = (path: string) => path.replace(/\.(?:ts|tsx|js|jsx|mjs)$/i, '')

  for (const getName of [(path: string) => path, withoutExtension]) {
    const groups = new Map<string, string[]>()
    for (const path of [...paths].sort()) {
      const name = getName(path)
      const key = name.toLowerCase()
      const group = groups.get(key) ?? []
      for (const other of group) {
        if (getName(other) !== name) collisions.add(`${other} and ${path}`)
      }
      group.push(path)
      groups.set(key, group)
    }
  }

  return [...collisions].sort()
}

describe('frontend file name contract', () => {
  it('detects case differences between extensionless import paths', () => {
    expect(findCaseCollisions(['Foo.tsx', 'foo.ts'])).toEqual(['Foo.tsx and foo.ts'])
  })

  it('reports a full file name collision once', () => {
    expect(findCaseCollisions(['Foo.ts', 'foo.ts'])).toEqual(['Foo.ts and foo.ts'])
    expect(findCaseCollisions(['foo.ts', 'foo.TS'])).toEqual(['foo.TS and foo.ts'])
  })

  it('allows identical stems with different extensions and matches only within a folder', () => {
    expect(findCaseCollisions([
      'useJobTerminalInvalidation.test.ts',
      'useJobTerminalInvalidation.test.tsx',
      'forms/Foo.tsx',
      'pages/foo.ts',
    ])).toEqual([])
  })

  it('has no case collisions in src', () => {
    const directory = dirname(fileURLToPath(import.meta.url))
    const collisions = findCaseCollisions(listFiles(directory))
    expect(collisions, [
      'Rename one file in each pair and update its imports so the names differ beyond case.',
      ...collisions,
    ].join('\n')).toEqual([])
  })
})
