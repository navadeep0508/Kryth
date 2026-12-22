# Startup & Onboarding Flow

```mermaid
flowchart TD
    LAUNCH["Launch KRYTH (Windows x64)"] --> SPLASH["KrythSplashScreen.tsx\n(5.5% #165DFF glow, 2px rail, v0.1.0)"]
    SPLASH --> SIDE["Tauri starts Python sidecar\n(python -m kryth.bridge --ws --gui-launch)"]
    SIDE --> CHECK{"Ready within 6s?"}
    CHECK -- No --> SLOW["Inline Retry Pill +\nCollapsible Error Summary"]
    SLOW --> SIDE
    CHECK -- Yes --> FIRST{"First run?"}
    FIRST -- Yes --> ONB["OnboardingShell.tsx\n(max-w-560px centered card)"]
    ONB --> PROV["Configure Model Provider"]
    PROV --> WORK["Select Workspace Folder"]
    WORK --> HOME["KrythHomeScreen.tsx\n(What should we build?)"]
    FIRST -- No --> HOME
```

- Enter/Esc keyboard navigation works throughout onboarding.
- Local builds crossfade directly from splash to either onboarding or the main light-mode workspace without theme flashes.
