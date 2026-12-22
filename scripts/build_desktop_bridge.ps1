<#
.SYNOPSIS
Builds the standalone Windows sidecar executable `kryth-bridge-x86_64-pc-windows-msvc.exe`
using PyInstaller inside an isolated uv virtual environment.
#>
[CmdletBinding()]
param(
    [string]$TargetTriple = "x86_64-pc-windows-msvc",
    [string]$VenvPath = $(Join-Path $env:TEMP "kryth-packaging-venv"),
    [string]$PythonVersion = ">=3.11,<3.15",
    [string]$PyInstallerSpec = "pyinstaller>=6.16.0,<7.0"
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$OutDir = Join-Path $RepoRoot "apps\desktop\src-tauri\binaries"
$ExeName = "kryth-bridge-$TargetTriple.exe"
$ExePath = Join-Path $OutDir $ExeName
$WorkDir = Join-Path $env:TEMP "kryth-pyinstaller-work"
$SpecDir = Join-Path $env:TEMP "kryth-pyinstaller-spec"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "uv is required to build the standalone bridge in an isolated environment."
    exit 1
}

Write-Host "Creating isolated packaging venv (Python $PythonVersion) at $VenvPath..."
uv venv $VenvPath --python $PythonVersion --clear
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Error "Packaging venv python not found at $VenvPython"
    exit 1
}

Write-Host "Installing kryth and $PyInstallerSpec into packaging venv..."
uv pip install --python $VenvPython -e $RepoRoot "$PyInstallerSpec" "patchright>=1.64,<2"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
New-Item -ItemType Directory -Force -Path $SpecDir | Out-Null

$PyInstallerArgs = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onefile",
    "--windowed",
    "--name", "kryth-bridge-$TargetTriple",
    "--distpath", $OutDir,
    "--workpath", $WorkDir,
    "--specpath", $SpecDir,
    "--paths", $RepoRoot,
    "--hidden-import", "tiktoken_ext.openai_public",
    "--hidden-import", "tiktoken_ext",
    "--hidden-import", "keyring.backends.Windows",
    "--collect-submodules", "kryth",
    "--collect-submodules", "agent",
    "--collect-submodules", "client",
    "--collect-submodules", "config",
    "--collect-submodules", "context",
    "--collect-submodules", "hooks",
    "--collect-submodules", "prompts",
    "--collect-submodules", "safety",
    "--collect-submodules", "tools",
    "--collect-submodules", "utils",
    "--collect-all", "patchright",
    "--collect-data", "tiktoken",
    "--collect-data", "certifi",
    "--collect-data", "tools.skills",
    # Bundle pre-downloaded tiktoken encoding data files so cl100k_base and
    # other encodings work without internet access in the packaged bridge.
    # Use --add-data (not --collect-data) because scripts/tiktoken_cache is
    # a data directory, not a Python package.
    "--add-data", "$RepoRoot/scripts/tiktoken_cache;scripts/tiktoken_cache",
    # tiktoken_ext is a namespace package; collect its submodules explicitly.
    "--collect-submodules", "tiktoken_ext",
    (Join-Path $RepoRoot "kryth\bridge\__main__.py")
)

Write-Host "Building $ExeName..."
& $VenvPython @PyInstallerArgs
if ($LASTEXITCODE -ne 0) {
    Write-Error "PyInstaller build failed with exit code $LASTEXITCODE"
    exit $LASTEXITCODE
}

if (-not (Test-Path $ExePath)) {
    Write-Error "Expected sidecar executable was not created at $ExePath"
    exit 1
}

$SizeMB = [math]::Round((Get-Item $ExePath).Length / 1MB, 2)
Write-Host "Built $ExePath ($SizeMB MB)"

Write-Host "Running --describe smoke test..."
$Psi = New-Object System.Diagnostics.ProcessStartInfo
$Psi.FileName = $ExePath
$Psi.Arguments = "--describe --cwd `"$RepoRoot`" --data-root `"$WorkDir`""
$Psi.RedirectStandardOutput = $true
$Psi.RedirectStandardError = $true
$Psi.UseShellExecute = $false
$Psi.CreateNoWindow = $true
$Proc = [System.Diagnostics.Process]::Start($Psi)
$DescribeJson = $Proc.StandardOutput.ReadToEnd()
$DescribeErr = $Proc.StandardError.ReadToEnd()
$Proc.WaitForExit()
if ($Proc.ExitCode -ne 0) {
    Write-Error "Sidecar --describe smoke test failed with exit code $($Proc.ExitCode): $DescribeErr"
    exit $Proc.ExitCode
}
$Parsed = $DescribeJson | ConvertFrom-Json
if ($Parsed.serviceName -ne "kryth-bridge" -or $Parsed.bridgeProtocolVersion -ne "1.0") {
    Write-Error "Unexpected --describe output: $DescribeJson"
    exit 1
}
Write-Host "Smoke test passed: serviceName=$($Parsed.serviceName) protocol=$($Parsed.bridgeProtocolVersion)"
