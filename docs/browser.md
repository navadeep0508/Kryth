# Integrated Browser (WebView2)

KRYTH embeds child WebView2 browser panes directly inside the dynamic right panel:
- **Dynamic visibility:** The right panel starts closed on plain chats and opens automatically when a browser tool action or `browser_autonomous_task` starts or navigates to a new URL, while respecting manual dismissal.
- **Tabs & toolbar:** Multi-tab strip, back/forward/reload, URL bar, **Ask KRYTH** element picker, expand/collapse controls.
- **Visual state:** Uses a subtle hairline border at rest and shows the blue viewport glow only while an agent browser action is actively executing.
- **Isolation:** KRYTH does not inject its own theme styles into third-party websites.
