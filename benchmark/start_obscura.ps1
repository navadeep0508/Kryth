$env:OBSCURA_CDP_ALLOWED_ORIGINS = '*'
$proc = Start-Process -FilePath 'C:\Users\navadeep\Documents\projects\kryth\benchmark\obscura\extracted\obscura.exe' -ArgumentList 'serve','--port','9223' -WindowStyle Hidden -PassThru
Write-Output ("OBSCURA_PID: " + $proc.Id)
Start-Sleep -Seconds 3
Write-Output "OBSCURA_STARTED"
