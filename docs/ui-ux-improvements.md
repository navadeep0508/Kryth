# KRYTH Desktop UI/UX Improvements

## Key Improvements Made

1. **True layered Dark Mode** replacing the light-locked dark selector block in `apps/desktop/src/styles/tokens.css`, preserving KRYTH's monochrome foundation and brand blue accent (`#165DFF` light / `#5B92FF` dark for accessible contrast).
2. **Zero-flash dark startup** by adding `html[data-theme="dark"]` splash styling in `index.html` and toggling `.dark` inside `public/theme-init.js`.
3. **Atomic theme synchronization** across DOM root (`data-theme`, `.dark`, `colorScheme`, `backgroundColor`), Tauri native window (`setTheme`), Shiki code blocks (`KrythMarkdown.tsx`), xterm terminal (`KrythTerminalView.tsx`), and tool call cards (`tool-call-card-clean.tsx`).
4. **Adaptive markdown & progress surfaces** in `src/app/index.css` using semantic tokens and `color-mix()` for callouts, inline code, table stripes, and progress bars.
5. **Dynamic right-panel visibility** (completed in the preceding step) so plain chat starts full-width and the right panel opens/collapses contextually without fighting manual dismissal.
