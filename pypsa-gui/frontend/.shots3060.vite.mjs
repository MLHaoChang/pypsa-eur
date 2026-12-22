// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Run from pypsa-gui/frontend: the harness page on :5181, /api to :8010.
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
const root = process.cwd()
const s = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()],
  server: { host: '127.0.0.1', port: 5181, strictPort: true, proxy: { '/api': 'http://127.0.0.1:8010' }, fs: { allow: [root, `${root}/../backend/services/figure_words.json`] } } })
await s.listen()
