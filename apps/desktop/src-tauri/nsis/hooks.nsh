; KRYTH Desktop — NSIS Installer UI Customization Hooks (Light Theme)
; Included before MUI pages are registered by Tauri's bundled NSIS template.

; Crisp right-aligned header emblem with no DPI stretching blur.
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP_NOSTRETCH
!define MUI_HEADERIMAGE_UNBITMAP_NOSTRETCH
!define MUI_WELCOMEFINISHPAGE_BITMAP_NOSTRETCH

; Light-first KRYTH surface and text palette.
!define MUI_BGCOLOR "FFFFFF"
!define MUI_TEXTCOLOR "0F172A"

; 1. Welcome page
!define MUI_WELCOMEPAGE_TITLE "Welcome to KRYTH Desktop"
!define MUI_WELCOMEPAGE_TITLE_3LINES
!define MUI_WELCOMEPAGE_TEXT "Think. Build. Execute. Verify.$\r$\n$\r$\nInstall KRYTH Desktop v${VERSION} — your local AI coding IDE and browser agent workspace.$\r$\n$\r$\nYour existing projects, settings, and provider configuration are preserved during upgrades. Click Next to continue."

; 2. Installation location page
!define MUI_DIRECTORYPAGE_TEXT_TOP "Select where to install KRYTH Desktop. The default location installs for your Windows user account without requiring administrator privileges."

; 3. Installation progress page
!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "Installation complete"
!define MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT "KRYTH Desktop files have been copied successfully."
!define MUI_INSTFILESPAGE_ABORTHEADER_TEXT "Installation cancelled"
!define MUI_INSTFILESPAGE_ABORTHEADER_SUBTEXT "Setup did not finish. You can rerun this installer anytime to retry."

; 4. Finish page
!define MUI_FINISHPAGE_TITLE "KRYTH Desktop is ready"
!define MUI_FINISHPAGE_TITLE_3LINES
!define MUI_FINISHPAGE_TEXT "KRYTH Desktop v${VERSION} has been installed on your computer.$\r$\n$\r$\nIf KRYTH ever reports a startup issue, diagnostic logs are saved to:$\r$\n%LOCALAPPDATA%\com.kryth.desktop\logs\startup.log"
!define MUI_FINISHPAGE_RUN_TEXT "Launch KRYTH Desktop now"
!define MUI_FINISHPAGE_BUTTON "Finish"

; 5. Abort / recovery prompt
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "Are you sure you want to cancel KRYTH Desktop setup? Your existing data and configuration will not be removed."
