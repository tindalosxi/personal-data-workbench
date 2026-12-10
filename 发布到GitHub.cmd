@echo off
chcp 65001 >nul
title 发布到 GitHub
cd /d "%~dp0"

REM ---- 找一个能用的 Python（PATH 里的 python 可能是应用商店占位符）----
set PY=
for %%P in (python.exe) do if not defined PY if exist "%%~$PATH:P" set PY=%%~$PATH:P
if defined PY (
  "%PY%" -c "import sys" >nul 2>&1 || set PY=
)
if not defined PY (
  py -3 -c "import sys" >nul 2>&1 && set PY=py -3
)
if not defined PY (
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe
)
if not defined PY (
  if exist "C:\Users\%USERNAME%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" set PY=C:\Users\%USERNAME%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
)
if not defined PY (
  echo [x] 没找到可用的 Python。装一个 3.9+ 后重试，或手动执行：
  echo     python scripts\push_github.py ^<仓库地址^>
  pause
  exit /b 1
)

echo ============================================
echo  一步发布到 GitHub（不需要装 git）
echo ============================================
echo.
echo 1) 先建空仓库：https://github.com/new
echo    仓库名建议 personal-doc-factory，不要勾 README / .gitignore / LICENSE
echo.
echo 2) 生成令牌：https://github.com/settings/tokens/new?scopes=repo （勾 repo）
echo.
set /p SLUG=仓库地址（如 https://github.com/you/personal-doc-factory）:
echo.
set /p TOKEN=粘贴令牌后回车（屏幕不回显）:
echo.
set GH_TOKEN=%TOKEN%
%PY% scripts\push_github.py "%SLUG%"
set RC=%ERRORLEVEL%
echo.
if "%RC%"=="0" (
  echo [√] 推送完成，去看 https://github.com/ 你的仓库
) else (
  echo [x] 推送失败，看上面提示；令牌/仓库名/网络三选一排查
)
pause
