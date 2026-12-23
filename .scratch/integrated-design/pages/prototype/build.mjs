// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE, throwaway. One command builds one HTML file from the app's own tokens and components:
//   node .scratch/integrated-design/pages/prototype/build.mjs [outFile]
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const FE = path.resolve(here, '../../../../pypsa-gui/frontend')
const req = createRequire(path.join(FE, 'package.json'))
const load = async m => import(pathToFileURL(req.resolve(m)).href)
const { build } = await load('vite')
const tailwind = (await load('@tailwindcss/vite')).default
const out = path.resolve(process.argv[2] || path.join(here, 'dist', 'integrated-design-prototype.html'))
const res = await build({
  configFile: false, root: here, logLevel: 'error', publicDir: false,
  plugins: [tailwind()],
  esbuild: { jsx: 'automatic' },
  define: { 'process.env.NODE_ENV': '"production"' },
  resolve: { alias: [
    { find: '@app', replacement: path.join(FE, 'src') },
    { find: '@fonts', replacement: path.join(FE, 'public/fonts') },
    { find: /^(react|react-dom|recharts|lucide-react)(\/.*)?$/, replacement: `${FE}/node_modules/$1$2` },
  ] },
  build: { write: false, assetsInlineLimit: 1e8, cssCodeSplit: false, modulePreload: false,
    rollupOptions: { input: path.join(here, 'main.tsx'), output: { format: 'iife', inlineDynamicImports: true } } },
})
const files = (Array.isArray(res) ? res[0] : res).output
const js = files.filter(f => f.type === 'chunk').map(f => f.code).join('\n').replaceAll('</script', '<\\/script')
const css = files.filter(f => f.fileName.endsWith('.css')).map(f => f.source).join('\n')
fs.mkdirSync(path.dirname(out), { recursive: true })
const about = '<meta name="claude:search" content="Clickable design prototype of an energy planning app: the goal setup, the run, the result page and the report part of a combined cost and reliability design. The reader switches site type, state and version in the bar at the bottom. Most figures are examples; a line under the header says which.">'
fs.writeFileSync(out, `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Integrated design prototype</title>${about}<style>${css}</style></head><body><div id="root"></div><script>${js}</script></body></html>`)
// The same page as an Artifact wants it: content only, no document skeleton.
fs.writeFileSync(out.replace(/\.html$/, '.artifact.html'), `<title>Integrated design prototype</title><meta name="claude:viewport-fit-sides" content="cover">
<meta name="claude:search" content="Clickable prototype of two screens of an energy planning tool: the goal setup and the result page of the integrated design. Switch between Guided and Expert, light and dark, and every state of a run. All figures are invented.">
<style>${css}</style><div id="root"></div><script>${js}</script>`)
console.log(out, Math.round(fs.statSync(out).size / 1024), 'kB')
