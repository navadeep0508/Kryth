$zip = "C:\Users\navadeep\Documents\projects\kryth\benchmark\obscura\obscura-x86_64-windows.zip"
$dest = "C:\Users\navadeep\Documents\projects\kryth\benchmark\obscura\extracted"
New-Item -ItemType Directory -Force -Path $dest | Out-Null
Expand-Archive -Path $zip -DestinationPath $dest -Force
Write-Output "EXTRACT_OK"
Get-ChildItem -Path $dest -Recurse | Select-Object Name, Length | Format-Table -AutoSize
