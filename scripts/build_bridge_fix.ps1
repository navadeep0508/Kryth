$ErrorActionPreference = "Stop"

$VenvRoot = Join-Path $env:TEMP 'kryth-packaging-venv'
$VenvPython = Join-Path $VenvRoot 'Scripts\python.exe'
$RepoRoot = 'C:\Users\navadeep\Documents\projects\kryth'
$OutDir = Join-Path $RepoRoot 'apps\desktop\src-tauri\binaries'
$WorkDir = Join-Path $env:TEMP 'kryth-pyinstaller-work'
$SpecDir = Join-Path $env:TEMP 'kryth-pyinstaller-spec'

Remove-Item $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $SpecDir -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
New-Item -ItemType Directory -Force -Path $SpecDir | Out-Null

$args = @(
    '-m', 'PyInstaller',
    '--noconfirm', '--clean', '--onefile', '--windowed',
    '--name', 'kryth-bridge-x86_64-pc-windows-msvc',
    '--distpath', $OutDir,
    '--workpath', $WorkDir,
    '--specpath', $SpecDir,
    '--paths', $RepoRoot,
    '--hidden-import', 'tiktoken_ext.openai_public',
    '--hidden-import', 'tiktoken_ext',
    '--hidden-import', 'keyring.backends.Windows',
    '--collect-submodules', 'kryth',
    '--collect-submodules', 'agent',
    '--collect-submodules', 'client',
    '--collect-submodules', 'config',
    '--collect-submodules', 'context',
    '--collect-submodules', 'hooks',
    '--collect-submodules', 'prompts',
    '--collect-submodules', 'safety',
    '--collect-submodules', 'tools',
    '--collect-submodules', 'utils',
    '--collect-data', 'tiktoken',
    '--collect-data', 'certifi',
    '--collect-data', 'tools.skills',
    '--add-data', 'C:/Users/navadeep/Documents/projects/kryth/scripts/tiktoken_cache;scripts/tiktoken_cache',
    '--collect-submodules', 'tiktoken_ext',
    (Join-Path $RepoRoot 'kryth\bridge\__main__.py')
)

Write-Host "Running PyInstaller with $VenvPython..."
& $VenvPython @args
if ($LASTEXITCODE -ne 0) { Write-Error "PyInstaller failed with exit code $LASTEXITCODE"; exit $LASTEXITCODE }

$ExePath = Join-Path $OutDir 'kryth-bridge-x86_64-pc-windows-msvc.exe'
if (Test-Path $ExePath) {
    $size = [math]::Round((Get-Item $ExePath).Length / 1MB, 2)
    Write-Host "SUCCESS: Built $ExePath ($size MB)"
} else {
    Write-Error "Expected exe not found at $ExePath"
    exit 1
}
