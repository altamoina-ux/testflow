@echo off
setlocal EnableExtensions
chcp 65001 >nul
pushd "%~dp0.." || exit /b 1
set "PY=.venv\Scripts\python.exe"
set "CHECK=%~dp0check_env.py"
set "NEED_SETUP="

rem 新电脑首次运行：没有 .venv，或 .venv 解释器 / 依赖不可用 → 自动准备环境
if not exist "%PY%" set "NEED_SETUP=1"
if not defined NEED_SETUP (
  "%PY%" "%CHECK%" --deps --quiet >nul 2>nul
  if errorlevel 1 set "NEED_SETUP=1"
)
if not defined NEED_SETUP goto :env_ready

echo [TestFlow] 未检测到可用的运行环境，正在自动准备（首次需要联网）...
set "TESTFLOW_NO_PAUSE=1"
call "%~dp0setup.bat"
set "SETUP_CODE=%ERRORLEVEL%"
set "TESTFLOW_NO_PAUSE="
if not "%SETUP_CODE%"=="0" (
  echo 环境自动准备失败，请查看上面的提示后重试。
  popd
  endlocal & exit /b 1
)

:env_ready
"%PY%" -X utf8 -m testflow serve %*
set "CODE=%ERRORLEVEL%"
popd
if not "%CODE%"=="0" (
  echo.
  echo TestFlow 已退出（退出码 %CODE%）。
  echo 如果端口被占用，可尝试：scripts\start.bat --port 8610
  if not defined TESTFLOW_NO_PAUSE pause
)
endlocal & exit /b %CODE%
