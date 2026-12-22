/* Pre-paint light-only theme initializer (CSP script-src 'self' compliant) */
(function initKrythTheme() {
  try {
    var root = document.documentElement
    root.dataset.theme = 'light'
    root.classList.remove('dark')
    root.style.colorScheme = 'light'
    root.style.backgroundColor = '#FFFFFF'
  } catch (_err) {
    document.documentElement.dataset.theme = 'light'
    document.documentElement.style.colorScheme = 'light'
  }
})()
