// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Run from pypsa-gui/frontend: the harness page on :5181, /api to :8010.
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
const root = process.cwd()
// Its own cache: the :5180 server would invalidate a shared one, and the page then loads nothing (504).
const s = await createServer({ configFile: false, root, cacheDir: 'node_modules/.vite-shots3060', appType: 'mpa', plugins: [react(), tailwindcss()],
  server: { host: '127.0.0.1', port: 5181, strictPort: true, proxy: { '/api': 'http://127.0.0.1:8010' }, fs: { allow: [root, `${root}/../backend/services/figure_words.json`] } } })
await s.listen()
