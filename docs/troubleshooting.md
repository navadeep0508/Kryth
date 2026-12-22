# Troubleshooting

- **Bridge fails to connect on splash:** After 6 seconds KRYTH shows a calm **Retry** pill. Verify Python 3.11–3.14 is accessible and inspect the collapsible error summary.
- **PowerShell `&&` error:** Windows PowerShell 5.1 does not support `&&`. Use `;` or pass the `cwd` parameter explicitly.
- **SmartScreen prompt on Windows:** Local builds are unsigned until signed with an Authenticode certificate.
- **WebView2 missing:** Ensure Microsoft Edge WebView2 Runtime is installed (pre-installed on Windows 11).
- **Model connection error:** Check provider URL, API key, and network access in **Settings → Models & Keys**.
