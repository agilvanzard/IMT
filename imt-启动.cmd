@echo off
title iMT 管理器 v6.5
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "LOGFILE=启动日志.txt"
echo [%date% %time%] 启动器运行 >> "%LOGFILE%" 2>nul

set "PYEXE="
if exist "runtime\python.exe" set "PYEXE=runtime\python.exe"
if not defined PYEXE (
  where python >nul 2>&1 && set "PYEXE=python"
)
if not defined PYEXE (
  where py >nul 2>&1 && set "PYEXE=py"
)
if not defined PYEXE (
  echo [错误] 未找到 Python：请安装 Python 3.8+，或把 runtime 文件夹放到本目录
  pause
  exit /b 1
)

start "" /min "%PYEXE%" "main.py"

set /a TRY=0
:WAIT
timeout /t 2 /nobreak >nul
curl -s -o nul -m 3 http://127.0.0.1:8899/api/user/info
if not errorlevel 1 goto OPEN
set /a TRY=%TRY%+1
if %TRY% lss 15 goto WAIT
echo [错误] 启动超时，请查看 启动日志.txt 后重试
pause
exit /b 1

:OPEN
echo 启动成功！浏览器正在打开 http://127.0.0.1:8899/
echo [%date% %time%] iMT 管理器启动成功 >> "%LOGFILE%" 2>nul
start "" "http://127.0.0.1:8899/"
timeout /t 2 /nobreak >nul
exit /b 0
