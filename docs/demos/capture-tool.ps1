<#
.SYNOPSIS
    Captures genuine KRYTH desktop screenshots, 30fps MP4 demos, and optimized GIFs
    on an interactive Windows desktop (WinSta0\Default) using FFmpeg gdigrab.

.DESCRIPTION
    Run this script from your normal Windows PowerShell terminal while KRYTH is
    open and visible (and after hiding any API keys, emails, or personal paths).

.EXAMPLE
    .\docs\demos\capture-tool.ps1 -Mode list
    .\docs\demos\capture-tool.ps1 -Mode screenshot -Name 01-main-workspace
    .\docs\demos\capture-tool.ps1 -Mode record -Demo 1 -Duration 75
    .\docs\demos\capture-tool.ps1 -Mode record -Demo 4 -Duration 55 -MakeGif
#>
[CmdletBinding()]
param(
    [ValidateSet("list", "screenshot", "record")]
    [string]$Mode = "list",

    [string]$Name = "",

    [ValidateRange(0, 7)]
    [int]$Demo = 0,

    [ValidateRange(5, 180)]
    [int]$Duration = 60,

    [switch]$MakeGif,

    [switch]$FullScreen,

    [switch]$HideCursor,

    [int]$Fps = 30
)

$ErrorActionPreference = "Stop"

# Refresh PATH from Machine/User registry and fallback to C:\ffmpeg\bin
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -and (Test-Path "C:\ffmpeg\bin\ffmpeg.exe")) {
    $env:Path = "C:\ffmpeg\bin;" + $env:Path
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$shotDir = Join-Path $repoRoot "docs\media\screenshots"
$videoDir = Join-Path $repoRoot "docs\media\videos"
$gifDir = Join-Path $repoRoot "docs\media\gifs"

$demoMap = @{
    1 = "demo-01-product-overview"
    2 = "demo-02-agent-workflow"
    3 = "demo-03-browser-integration"
    4 = "demo-04-tool-execution"
    5 = "demo-05-skills-and-mcp"
    6 = "demo-06-install-and-first-launch"
    7 = "demo-07-architecture-overview"
}

$plannedShots = @(
    "01-main-workspace",
    "02-agent-conversation",
    "03-task-execution",
    "04-tool-details-and-retry-blocked",
    "05-browser-panel",
    "06-browser-tabs-toolbar",
    "07-skills",
    "08-mcp",
    "09-memory",
    "10-checkpoints",
    "11-settings",
    "12-onboarding"
)

if ($Mode -eq "list") {
    Write-Host "`nPlanned Live Screenshots (docs/media/screenshots/<name>.png):" -ForegroundColor Cyan
    foreach ($s in $plannedShots) {
        $exists = Test-Path (Join-Path $shotDir "$s.png")
        $tag = if ($exists) { "[DONE]" } else { "[PENDING]" }
        Write-Host "  $tag $s"
    }
    Write-Host "`nPlanned Interactive Demos (docs/media/videos/<slug>.mp4):" -ForegroundColor Cyan
    foreach ($k in ($demoMap.Keys | Sort-Object)) {
        $slug = $demoMap[$k]
        $exists = Test-Path (Join-Path $videoDir "$slug.mp4")
        $tag = if ($exists) { "[DONE]" } else { "[PENDING]" }
        Write-Host "  $tag Demo $k -> $slug.mp4"
    }
    Write-Host ""
    return
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    throw "ffmpeg not found on PATH. Install FFmpeg 64-bit and add its bin/ folder to PATH."
}

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class KrythWinBounds {
    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll")]
    public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")]
    public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")]
    public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("dwmapi.dll")]
    public static extern int DwmGetWindowAttribute(IntPtr hwnd, int dwAttribute, out RECT pvAttribute, int cbAttribute);
    public static bool EnablePerMonitorDpi() {
        try { return SetProcessDpiAwarenessContext(new IntPtr(-4)); }
        catch { try { return SetProcessDPIAware(); } catch { return false; } }
    }
    public static RECT GetPhysicalBounds(IntPtr hwnd) {
        RECT rect;
        // DWMWA_EXTENDED_FRAME_BOUNDS (9) gives exact visible frame without shadow bleed
        int hr = DwmGetWindowAttribute(hwnd, 9, out rect, Marshal.SizeOf(typeof(RECT)));
        if (hr != 0 || rect.Right <= rect.Left || rect.Bottom <= rect.Top) {
            GetWindowRect(hwnd, out rect);
        }
        return rect;
    }
}
"@ -ErrorAction SilentlyContinue

[void][KrythWinBounds]::EnablePerMonitorDpi()

function Get-CaptureArgs {
    $mouse = if ($HideCursor) { @("-draw_mouse", "0") } else { @() }
    if ($FullScreen) {
        return @("-f", "gdigrab", "-framerate", "$Fps") + $mouse + @("-i", "desktop")
    }
    $proc = Get-Process -Name "kryth-desktop" -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowHandle -ne [IntPtr]::Zero } |
        Select-Object -First 1
    if (-not $proc) {
        throw "No visible 'kryth-desktop' window found. Launch KRYTH first, or pass -FullScreen."
    }
    [void][KrythWinBounds]::SetForegroundWindow($proc.MainWindowHandle)
    Start-Sleep -Milliseconds 400
    $rect = [KrythWinBounds]::GetPhysicalBounds($proc.MainWindowHandle)
    $w = $rect.Right - $rect.Left
    $h = $rect.Bottom - $rect.Top
    # libx264 yuv420p requires even dimensions
    if ($w % 2 -ne 0) { $w -= 1 }
    if ($h % 2 -ne 0) { $h -= 1 }
    if ($w -lt 200 -or $h -lt 200) {
        throw "KRYTH window bounds look invalid (${w}x${h}). Restore/maximize KRYTH and retry."
    }
    return @("-f", "gdigrab", "-framerate", "$Fps") + $mouse + @(
        "-offset_x", "$($rect.Left)",
        "-offset_y", "$($rect.Top)",
        "-video_size", "${w}x${h}",
        "-i", "desktop"
    )
}

New-Item -ItemType Directory -Force -Path $shotDir, $videoDir, $gifDir | Out-Null

if ($Mode -eq "screenshot") {
    if (-not $Name) {
        throw "Pass -Name (for example: -Name 01-main-workspace). Run with -Mode list to see planned names."
    }
    $safeName = $Name -replace '[^A-Za-z0-9._-]', '-'
    $out = Join-Path $shotDir "$safeName.png"
    $cap = Get-CaptureArgs
    & ffmpeg -y -v error @cap -frames:v 1 $out
    if ($LASTEXITCODE -ne 0) { throw "FFmpeg screenshot capture failed ($LASTEXITCODE)." }
    $bytes = (Get-Item $out).Length
    Write-Host "Captured screenshot: $out ($bytes bytes)" -ForegroundColor Green
    return
}

if ($Mode -eq "record") {
    if (-not $demoMap.ContainsKey($Demo)) {
        throw "Pass -Demo 1 through 7. Run with -Mode list to see planned demos."
    }
    $slug = $demoMap[$Demo]
    $mp4 = Join-Path $videoDir "$slug.mp4"
    $cap = Get-CaptureArgs
    Write-Host "Recording Demo $Demo ($Duration s) to $mp4 — press Ctrl+C to stop early..." -ForegroundColor Cyan
    & ffmpeg -y -v warning @cap -t $Duration `
        -c:v libx264 -crf 18 -preset medium -pix_fmt yuv420p -movflags +faststart $mp4
    if ($LASTEXITCODE -ne 0) { throw "FFmpeg recording failed ($LASTEXITCODE)." }
    Write-Host "Saved MP4: $mp4 ($((Get-Item $mp4).Length) bytes)" -ForegroundColor Green

    if ($MakeGif) {
        $gif = Join-Path $gifDir "$slug.gif"
        Write-Host "Creating optimized GIF preview: $gif..." -ForegroundColor Cyan
        & ffmpeg -y -v error -i $mp4 `
            -vf "fps=10,scale=960:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128:stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=3" `
            $gif
        if ($LASTEXITCODE -ne 0) { throw "GIF conversion failed ($LASTEXITCODE)." }
        Write-Host "Saved GIF: $gif ($((Get-Item $gif).Length) bytes)" -ForegroundColor Green
    }
}
