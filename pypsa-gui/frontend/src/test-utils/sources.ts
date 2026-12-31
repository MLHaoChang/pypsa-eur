// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { existsSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

/** Every source file below a folder, tests left out; none when the folder is not there yet. For guards that read code. */
export function sources(dir: string, kind = /\.tsx?$/): string[] {
  if (!existsSync(dir)) return []
  return readdirSync(dir).flatMap(name => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path, kind)
    return kind.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}
