import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { krythSourceAnnotations } from './kryth-source-plugin.mjs'
import { krythCssSourceMaps } from './kryth-css-sourcemap-plugin.mjs'

const root = fileURLToPath(new URL('.', import.meta.url))

// Fixture for source-mapping verification: a real React + Tailwind + CSS-module
// app. It is not part of the shipped desktop app.
//
// Dev server:  http://127.0.0.1:5199/
// Production:  build first, then `npm run fixture:serve` (port 5200).
export default defineConfig({
  root,
  plugins: [krythSourceAnnotations({ root }), react(), krythCssSourceMaps({ root })],
  server: {
    host: '127.0.0.1',
    port: 5199,
    strictPort: true,
  },
  preview: {
    host: '127.0.0.1',
    port: 5200,
    strictPort: true,
  },
  // Deterministic CSS-module class names so the authored selector can be
  // recovered from the generated selector (the default name hashes are opaque).
  css: {
    modules: {
      generateScopedName: 'kryth_[name]__[local]',
    },
  },
  build: {
    sourcemap: true,
    cssCodeSplit: true,
    outDir: 'dist',
  },
})
