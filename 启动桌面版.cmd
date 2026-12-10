@echo off
rem Desktop launcher (ASCII only: cmd parses this file in the OEM codepage)
cd /d "%~dp0"

set "EXE=%~dp0desktop\runtime\DocFactoryAgent.exe"

if not exist "%EXE%" (
  echo Missing desktop runtime: desktop\runtime\DocFactoryAgent.exe
  echo Run once: python desktop\package.py
  pause
  exit /b 1
)

if not defined DOC_FACTORY_PYTHON (
  if exist "%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" (
    set "DOC_FACTORY_PYTHON=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
  )
)

rem Detach through PowerShell: the app must outlive this console window.
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%EXE%'"

rem If the previous window was force-killed, the single-instance lock may still be
rem held and the first launch can exit by itself. Check after 3s, fire once more.
ping -n 4 127.0.0.1 >nul
tasklist /fi "imagename eq DocFactoryAgent.exe" 2>nul | find /i "DocFactoryAgent.exe" >nul
if errorlevel 1 (
  powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%EXE%'"
)
