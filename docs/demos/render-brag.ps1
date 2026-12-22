# Renders the KRYTH /brag launch video once FFmpeg and FFprobe are installed on PATH.
$ErrorActionPreference = "Stop"

# Refresh PATH from system/user registry and fallback to C:\ffmpeg\bin
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -and (Test-Path "C:\ffmpeg\bin\ffmpeg.exe")) {
    $env:Path = "C:\ffmpeg\bin;" + $env:Path
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$compDir = Join-Path $repoRoot "brag-output\composition"
$outDir = Join-Path $repoRoot "brag-output"
$mp4 = Join-Path $outDir "brag.mp4"
$poster = Join-Path $outDir "brag.jpg"
$posterMp4 = Join-Path $outDir "brag.poster.mp4"

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    throw "ffmpeg not found on PATH. Install FFmpeg 64-bit (ffmpeg.exe + ffprobe.exe) and add its bin/ folder to PATH."
}
if (-not (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    throw "ffprobe not found on PATH. Install FFmpeg 64-bit (ffmpeg.exe + ffprobe.exe) and add its bin/ folder to PATH."
}

Push-Location $compDir
try {
    Write-Host "Running Hyperframes pre-render check..."
    npx hyperframes check
    if ($LASTEXITCODE -ne 0) { throw "hyperframes check failed ($LASTEXITCODE)" }

    Write-Host "Rendering brag.mp4 (delivery quality)..."
    npx hyperframes render --quality delivery --output ../brag.mp4
    if ($LASTEXITCODE -ne 0) { throw "hyperframes render failed ($LASTEXITCODE)" }
} finally {
    Pop-Location
}

Write-Host "Extracting settled poster frame at 18.9s..."
ffmpeg -y -ss 18.9 -i $mp4 -frames:v 1 -q:v 2 $poster
if ($LASTEXITCODE -ne 0) { throw "poster extraction failed ($LASTEXITCODE)" }

Write-Host "Baking poster as frame 0..."
ffmpeg -y -i $mp4 -i $poster `
    -filter_complex "[0:v][1:v]overlay=0:0:enable='eq(n,0)'[v]" `
    -map "[v]" -map "0:a?" -c:v libx264 -crf 18 -preset slow -pix_fmt yuv420p `
    -c:a copy -movflags +faststart $posterMp4
if ($LASTEXITCODE -ne 0) { throw "poster bake failed ($LASTEXITCODE)" }

Move-Item -Force $posterMp4 $mp4
Write-Host "Done: $mp4 and $poster"
