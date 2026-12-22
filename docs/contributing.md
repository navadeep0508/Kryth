# Contributing to KRYTH

See root [CONTRIBUTING.md](../CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md).

## Before Opening a PR
```powershell
npm --prefix apps/desktop run type-check
npm --prefix apps/desktop run build
python -m kryth.bridge --describe
python -m tools.core.agent_self_test
```
