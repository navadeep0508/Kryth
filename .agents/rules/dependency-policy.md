# Dependency policy

- Read the manifest, lockfile, package-manager configuration, cache state, and runtime version before changing dependencies.
- Use the repository's selected package manager and commit/update its lockfile together with intentional manifest changes.
- Prefer bounded retries and official registries/caches. Preserve integrity checks; never disable TLS or checksum validation.
- Do not run broad `audit fix`, force upgrades, or regenerate an entire lockfile without reviewing the exact graph diff.
- A dependency-major change requires explicit user approval. If blocked, document the exact incompatibility and continue independent work.
- Review direct and transitive advisories. Keep development-only findings distinct from shipped runtime exposure, but do not hide unresolved advisories.
