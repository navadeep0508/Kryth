# Rule: CLI_MUST_REMAIN_INTACT

**Priority:** HIGH

## Rule

The `kryth` CLI and PyPI package (`kryth==0.0.45`) must continue to work throughout all desktop development.

You MUST NOT:
- Modify `main.py` in ways that break existing CLI commands
- Remove any existing Click commands
- Change `pyproject.toml` package structure in ways that break installation
- Modify `kryth/bridge/__main__.py` in ways that break `python -m kryth.bridge`
- Remove or rename any existing CLI flags

You MAY:
- Add new CLI commands
- Add new flags to existing commands
- Add `--gui-launch` passthrough to the bridge in `main.py`

## Verification

```powershell
# Must always work
python main.py --help
python main.py run --help
python -m kryth.bridge --describe
python -m kryth.bridge --help
```
