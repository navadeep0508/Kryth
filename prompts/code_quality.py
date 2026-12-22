"""Ultra-concise, model-agnostic code-generation rules.

Kept short on purpose: every rule here is one that small models can follow
and that frontier models do not need to be told twice.
"""

from __future__ import annotations


def get_code_quality_section() -> str:
    return """# Code Generation Contract

**Batch & contract order**
- Write `types` and `data` files first, then components that import them.
- Never overwrite `package.json`, `tsconfig.json`, `next.config.*`, `globals.css` or `tailwind.config.*` with `multi_write`. Use `read_file` then `edit_file`.

**Tailwind v4 & layout**
- Never add an unlayered `* { margin: 0; padding: 0; }` reset outside `@layer base`.
- Wrap page content in `<main className="max-w-7xl mx-auto px-6 py-8">`; use the same horizontal padding as the navbar.
- Unified dark surfaces only: `bg-zinc-950` canvas, `bg-zinc-900` cards with `border-white/10`.
- Icon tints are translucent: `bg-blue-500/10 text-blue-400`. Never `bg-blue-50` or other light-mode tints.

**Derived data**
- Compute every count and percentage from the source array. Never hardcode a stat that can conflict with the data.

**Verify**
- Fix every compiler, linter and DOM layout error the harness reports before you finish.
"""


__all__ = ["get_code_quality_section"]
