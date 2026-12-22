import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { gunzipSync } from 'node:zlib'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { gzipAssetsPlugin } from './vite.gzip'

let dist: string
beforeEach(() => {
  dist = fs.mkdtempSync(path.join(os.tmpdir(), 'gzip-assets-'))
  fs.mkdirSync(path.join(dist, 'assets'))
})
afterEach(() => { fs.rmSync(dist, { recursive: true, force: true }) })

/** Run the plugin's hook as Vite does once the files are on disk. */
async function afterBuild(files: Record<string, string>) {
  for (const [name, text] of Object.entries(files)) fs.writeFileSync(path.join(dist, name), text)
  const hook = gzipAssetsPlugin().writeBundle as unknown as
    (options: { dir: string }, bundle: Record<string, unknown>) => Promise<void>
  await hook({ dir: dist }, files)
}

describe('gzipAssetsPlugin', () => {
  it('writes a .gz beside each asset that shrinks, and nowhere else', async () => {
    const script = 'console.log("app");'.repeat(200)
    await afterBuild({
      'assets/spa-B7rHIZCa.js': script,
      'assets/tiny-DEgxZGwM.js': 'x',
      'spa.html': '<html></html>'.repeat(200),
    })

    expect(fs.readdirSync(path.join(dist, 'assets')).sort())
      .toEqual(['spa-B7rHIZCa.js', 'spa-B7rHIZCa.js.gz', 'tiny-DEgxZGwM.js'])
    expect(fs.readdirSync(dist).sort()).toEqual(['assets', 'spa.html'])
    expect(gunzipSync(fs.readFileSync(path.join(dist, 'assets/spa-B7rHIZCa.js.gz'))).toString()).toBe(script)
  })
})
