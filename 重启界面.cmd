@echo off
rem Restart desktop app (ASCII only)
taskkill /IM DocFactoryAgent.exe /F >nul 2>nul
ping -n 3 127.0.0.1 >nul
call "%~dp0启动桌面版.cmd"