# Vendored upstream Agent Skills

These folders contain `SKILL.md` files copied verbatim (unmodified) from verified
upstream repositories. They are discovered by the same `SkillLoader` as every
other built-in skill; there is no separate loader, registry, or activation path.

| Upstream | Path here | License | Notes |
|---|---|---|---|
| [obra/superpowers](https://github.com/obra/superpowers) | `superpowers/<skill>/SKILL.md` | MIT (`superpowers/LICENSE`) | Copied verbatim from `skills/<name>/SKILL.md` on `main`. |

## Attribution obligations

- MIT requires the copyright notice and permission notice to be included with
  copies: `superpowers/LICENSE` carries the upstream notice verbatim. Do not
  delete it when packaging these files.
- Do not relicense these files. KRYTH-authored skills under
  `builtin/development/` are separate works.

## Deliberately not vendored

| Upstream | Reason |
|---|---|
| [trailofbits/skills](https://github.com/trailofbits/skills) | CC-BY-SA-4.0 is share-alike copyleft; vendoring into a proprietary product would impose that license on derived material. KRYTH ships its own `security-review` skill instead, written from primary sources. |
| [anthropics/skills](https://github.com/anthropics/skills) | No repository-wide license. Some folders are Apache-2.0 and `docx`/`pdf`/`pptx`/`xlsx` are explicitly source-available, not open source. Nothing is vendored without a per-folder license check. |
| [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) | No repository-wide `LICENSE` file was present at verification time, so the default is all rights reserved. Use the Skills Hub installer to pull individual skills into a user or workspace scope instead of vendoring. |
| [coderabbitai/skills](https://github.com/coderabbitai/skills) | License could not be verified at integration time; not vendored. |
| [fvadicamo/dev-agent-skills](https://github.com/fvadicamo/dev-agent-skills) | License could not be verified at integration time; not vendored. |

Installing any of the above through the Skills Hub (`install_skill`) is an
explicit user action that records source and SHA-256 in `.agents/.skill-lock.json`.
