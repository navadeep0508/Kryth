import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Tailwind resolves globs itself, so use forward slashes on Windows too.
const root = path.dirname(fileURLToPath(import.meta.url)).split(path.sep).join('/')

/** @type {import('tailwindcss').Config} */
export default {
  // Absolute globs: the dev server runs from apps/desktop, so relative globs
  // would scan the desktop app source instead of this fixture.
  content: [path.join(root, 'index.html'), path.join(root, 'src/**/*.{ts,tsx}')],
  theme: { extend: {} },
  plugins: [],
}
