# KRYTH Skills Catalog

Role skills provide actionable ownership-specific procedures. Existing subsystem skills remain canonical for their detailed contract. Run all shell commands with the workspace's required `rtk` prefix.

| Skill | Location | Purpose |
|---|---|---|
| `bridge-protocol` | `.agents/skills/bridge-protocol/SKILL.md` | HTTP/WS bridge endpoints, auth, events, and RPC commands |
| `tauri-sidecar` | `.agents/skills/tauri-sidecar/SKILL.md` | Starting, health-polling, and stopping the Python bridge in Rust |
| `react-panel` | `.agents/skills/react-panel/SKILL.md` | Monochrome React + Tailwind + Zustand panel conventions |
| `run-tests` | `.agents/skills/run-tests/SKILL.md` | Running Python, TUI, Desktop, and Rust test suites |
| `opentui` | `.agents/skills/opentui/SKILL.md` | OpenTUI terminal UI API, layout, input and testing references |

## Engineering roles

| Role | Skill |
|---|---|
| Principal architect | `kryth-architect` |
| Desktop integration | `desktop-engineer` |
| React frontend | `frontend-engineer` |
| Product/UI design | `ui-ux-engineer` |
| Tauri configuration | `tauri-engineer` |
| Rust native modules | `rust-engineer` |
| Python runtime adapter | `python-runtime-engineer` |
| Real agent workflows | `agent-integration` |
| Cross-process contract | `protocol-engineer` |
| Interactive terminal | `terminal-engineer` |
| Python browser integration | `browser-engineer` |
| Independent security review | `security-auditor` |
| Persistence and migrations | `database-engineer` |
| Safe Git integration | `git-engineer` |
| Monaco and file editing | `editor-engineer` |
| Independent acceptance testing | `qa-engineer` |
| Measurement and optimization | `performance-engineer` |
| Accessibility | `accessibility-engineer` |
| Windows packaging | `release-engineer` |
| Dependency recovery | `dependency-engineer` |

Every role file uses the required sections: mission, responsibilities, technical standards, architecture boundaries, implementation rules, security considerations, required tests, validation commands, failure scenarios, and definition of done. Role skills supplement the narrower bridge/approval/sidecar/panel/test/OpenTUI skills; they do not override policy rules.
