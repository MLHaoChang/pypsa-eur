import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { promisify } from 'node:util'
import { gzip } from 'node:zlib'
import type { Plugin } from 'vite'

const gzipAsync = promisify(gzip)

/**
 * Write a `.gz` file beside every file the build puts in `assets/`.
 *
 * The backend (`_DistAssets` in backend/main.py) sends it to browsers that
 * accept gzip. Compressing here costs the server nothing per request.
 */
export function gzipAssetsPlugin(): Plugin {
  return {
    name: 'pypsa-gzip-assets',
    apply: 'build',
    async writeBundle(options, bundle) {
      const outDir = options.dir
      if (!outDir) return
      const assets = Object.keys(bundle).filter(name => name.startsWith('assets/'))
      await Promise.all(assets.map(async name => {
        const file = path.join(outDir, name)
        const source = await fs.promises.readFile(file)
        const packed = await gzipAsync(source, { level: 9 })
        if (packed.length >= source.length) return
        // Renamed into place: browsers keep these for a year, so a running
        // server must never send a half-written one.
        await fs.promises.writeFile(`${file}.gz.tmp`, packed)
        await fs.promises.rename(`${file}.gz.tmp`, `${file}.gz`)
      }))
    },
  }
}

/**
 * Name `/brand.css` with a hash of its content in the built pages.
 *
 * The file keeps its name across versions, and a browser may still hold a copy
 * from before the backend sent cache headers. A changed file gets a new URL.
 */
export function brandCssVersionPlugin(): Plugin {
  let publicDir = ''
  return {
    name: 'pypsa-brand-css-version',
    apply: 'build',
    configResolved(config) { publicDir = config.publicDir },
    transformIndexHtml(html) {
      const css = fs.readFileSync(path.join(publicDir, 'brand.css'))
      const hash = createHash('sha256').update(css).digest('hex').slice(0, 8)
      if (!html.includes('href="/brand.css"')) throw new Error('page does not load /brand.css')
      return html.replace('href="/brand.css"', `href="/brand.css?v=${hash}"`)
    },
  }
}
