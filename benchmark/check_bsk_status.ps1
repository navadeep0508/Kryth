Get-Process -Id 16168 -ErrorAction SilentlyContinue | Select-Object Name, Id | Format-Table -AutoSize
Write-Host "---"
& 'C:\Users\navadeep\AppData\Local\kryth\browser\bsk.exe' status --json 2>&1
Write-Host "---"
& 'C:\Users\navadeep\AppData\Local\kryth\browser\bsk.exe' browsers 2>&1
