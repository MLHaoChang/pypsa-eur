import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { gunzipSync } from 'node:zlib'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { brandCssVersionPlugin, gzipAssetsPlugin } from './vite.static-files'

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

describe('brandCssVersionPlugin', () => {
  function builtPage(css: string, html = '<link rel="stylesheet" href="/brand.css" />') {
    fs.writeFileSync(path.join(dist, 'brand.css'), css)
    const plugin = brandCssVersionPlugin() as unknown as {
      configResolved: (config: { publicDir: string }) => void
      transformIndexHtml: (html: string) => string
    }
    plugin.configResolved({ publicDir: dist })
    return plugin.transformIndexHtml(html)
  }

  it('gives a changed brand.css a new address and an unchanged one the same', () => {
    const page = builtPage('body{}')
    expect(page).toMatch(/href="\/brand\.css\?v=[0-9a-f]{8}"/)
    expect(builtPage('body{}')).toBe(page)
    expect(builtPage('html{}')).not.toBe(page)
  })

  it('stops the build when a page no longer loads /brand.css', () => {
    expect(() => builtPage('body{}', '<html></html>')).toThrow('/brand.css')
  })
})
