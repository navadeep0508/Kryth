import path from 'node:path'
import { fileURLToPath } from 'node:url'

// The dev server runs from apps/desktop, which has its own tailwind.config.js.
// Point Tailwind at this fixture's config so its content globs are used.
const config = path.join(path.dirname(fileURLToPath(import.meta.url)), 'tailwind.config.js')

export default {
  plugins: {
    tailwindcss: { config },
    autoprefixer: {},
  },
}
