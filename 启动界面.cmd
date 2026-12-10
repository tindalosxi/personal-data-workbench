@echo off
chcp 65001 >nul
title 文档工厂 Agent
cd /d "%~dp0"

set "PY=python"
python --version >nul 2>nul
if errorlevel 1 (
  set "PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
)

"%PY%" --version >nul 2>nul
if errorlevel 1 (
  echo 没找到 python。请把本文件里的 PY 改成你机器上的 python 路径。
  pause
  exit /b 1
)

echo 正在启动界面：http://127.0.0.1:8765
echo 关掉这个窗口即停止服务。
"%PY%" agent\server.py --port 8765
pause
