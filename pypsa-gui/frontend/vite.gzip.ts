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
