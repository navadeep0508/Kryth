# Release policy

- A milestone is complete only when its acceptance criteria, required tests, security review, and docs have evidence.
- Installer claims require a built artifact plus clean install, upgrade, uninstall, and data-preservation checks on Windows.
- Do not claim signing, updater readiness, clean-machine compatibility, or PyPI/CLI independence without executing the corresponding check.
- Preserve user data during upgrades/uninstall and test that behavior with disposable profiles.
- Maintain a release-blocking list in `docs/DEVELOPMENT_STATUS.md`; any failed release-critical gate blocks v1.0.
- Never publish, sign, upload, or distribute an artifact without explicit authorization.
