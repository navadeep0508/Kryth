# KRYTH Phase 4 — PyInstaller Packaging & Startup Performance Report

## 1. Current Packaging Configuration

- **Script:** [scripts/build_desktop_bridge.ps1](file:///c:/Users/navadeep/Documents/projects/kryth/scripts/build_desktop_bridge.ps1)
- **Format:** PyInstaller 6.22.3 `--onefile --windowed` (`Python 3.14.10`, 67 packages including `openai`, `patchright`, `lxml`, `cryptography`, `pydantic`, `tiktoken`, `pywin32`, `pywinauto`, `python-docx`).
- **Binary:** `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` (`82.26 MB`).
- **Tauri Integration:** Bundled via `tauri.conf.json` `bundle.resources` and spawned by [sidecar/mod.rs](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src-tauri/src/sidecar/mod.rs).

## 2. Measured Overhead Breakdown

| Measurement | `.venv` Unpacked Python | Packaged `--onefile` (`82.26 MB`) | Delta (`--onefile` Unpack + AV Scan) |
|---|---:|---:|---:|
| `--describe` | `~7.7 ms` (importtime) | `2,933–3,015 ms` | **`~2.95 s`** |
| `T_spawn -> config_loaded_ms` | `~152 ms` | `2,954 ms` median (15 runs) | **`~2.80 s`** |
| `bridge_bound_ms` | `~35 ms` | `82.6 ms` median | `+47.6 ms` |
| Total `T0 -> composer_interactive` | — | `5,115 ms` median (`4,883 ms` cold) | `~58%` of TTI is `--onefile` unpack |

## 3. Trade-Off Analysis & Decision

- **`--onefile` (Current RC):** Single self-contained executable; zero multi-file DLL skew during NSIS upgrades; reliable `%TEMP%\_MEI*` cleanup on exit; proven across 103 Rust unit tests and 58 Phase 3/4 E2E runs.
- **`--onedir` (Deferred Post-RC):** Eliminates the `~2.8–2.95 s` per-launch `%TEMP%` extraction and Defender scan on fresh `.pyd`/`.dll` writes, bringing warm/cold TTI under `3 s`, but requires changing `sidecar/mod.rs` resolution and NSIS multi-file staging.
- **Phase 4 Decision:** Preserve `--onefile` for RC 0.1.0 stability (per Phase 4 rule against switching packaging architecture for a single benchmark) and never rely on Windows Defender exclusions.
