@echo off
rem Build a portable zip (ASCII only). Output: dist\doc-factory-agent-portable.zip
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root = (Get-Location).Path;" ^
  "$dist = Join-Path $root 'dist'; New-Item -ItemType Directory -Force -Path $dist | Out-Null;" ^
  "$out = Join-Path $dist 'doc-factory-agent-portable.zip';" ^
  "if (Test-Path $out) { Remove-Item $out -Force }" ^
  "Write-Host '打包中（约 300MB，稍等）…';" ^
  "$items = Get-ChildItem -LiteralPath $root -Force | Where-Object { $_.Name -notin @('backups','dist','.git') };" ^
  "Compress-Archive -LiteralPath $items.FullName -DestinationPath $out -CompressionLevel Optimal -Force;" ^
  "$mb = [math]::Round((Get-Item $out).Length/1MB,1);" ^
  "Write-Host ('完成：' + $out + '  ' + $mb + ' MB')"
echo.
pause