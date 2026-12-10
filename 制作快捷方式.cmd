@echo off
rem Create Desktop + Start Menu shortcuts (ASCII only)
setlocal
set "ROOT=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root = '%ROOT%'.TrimEnd('\');" ^
  "$exe = Join-Path $root 'desktop\runtime\DocFactoryAgent.exe';" ^
  "$lnk = Join-Path $root '启动桌面版.cmd';" ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$targets = @((Join-Path ([Environment]::GetFolderPath('Desktop')) '文档工厂 Agent.lnk'), (Join-Path ([Environment]::GetFolderPath('Programs')) '文档工厂 Agent.lnk'));" ^
  "foreach ($t in $targets) { $s = $ws.CreateShortcut($t); $s.TargetPath = $lnk; $s.WorkingDirectory = $root; $s.IconLocation = \"$exe,0\"; $s.Description = '个人数据中枢 - 文档工厂 Agent'; $s.Save(); Write-Host ('created: ' + $t) }"
echo.
echo Done. Shortcuts created on Desktop and in Start Menu.
pause