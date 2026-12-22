$proc = Start-Process -FilePath 'C:\Users\navadeep\AppData\Local\kryth\browser\bsk.exe' -ArgumentList 'daemon','start','--foreground' -WindowStyle Hidden -PassThru
Write-Output ("DAEMON_PID: " + $proc.Id)
Start-Sleep -Seconds 3
Write-Output "DAEMON_STARTED"
