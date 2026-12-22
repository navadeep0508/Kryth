# Browser Architecture

```mermaid
flowchart TD
    ACT["Agent Browser Action / User Click"] --> EXEC["KrythExecutionView.tsx\n(Context-aware trigger)"]
    EXEC -->|Closed by default| PANEL["Right Panel Container"]
    PANEL --> CHROME["KrythManagedBrowser.tsx\n(Tabs, nav arrows, Ask KRYTH, URL bar)"]
    CHROME --> WV2["Native WebView2 Viewport\n(Tauri 2 child webview)"]
    WV2 -. light chrome only .-> STYLE["Third-party page styles untouched"]
    ACT -->|Active interaction| GLOW["Subtle active viewport indicator"]
    EXEC -->|At rest| HAIR["Subtle #E5E7EB hairline divider"]
```

- KRYTH styles only its own browser chrome and overlays in light mode; it never injects KRYTH themes into third-party websites displayed inside WebView2.
- The browser pane opens automatically for browser tasks and respects manual dismissal.
