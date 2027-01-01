// The page with every shared part: `npm run gallery`, then /ui-gallery.html.
// Its own config, because it has no backend and so no sign-in; the app's server
// and build stay as they are.
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  appType: 'mpa',
  server: { host: '127.0.0.1', port: 5199, strictPort: true, open: false },
})
