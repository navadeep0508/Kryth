$url = "https://github.com/h4ckf0r0day/obscura/releases/latest/download/obscura-x86_64-windows.zip"
$out = "C:\Users\navadeep\Documents\projects\kryth\benchmark\obscura\obscura-x86_64-windows.zip"
try {
    Invoke-WebRequest -Uri $url -OutFile $out -TimeoutSec 90
    Write-Output "DOWNLOAD_OK"
    $item = Get-Item $out
    Write-Output ("SIZE: " + $item.Length)
} catch {
    Write-Output ("DOWNLOAD_FAILED: " + $_.Exception.Message)
}
