@echo off
setlocal EnableExtensions
chcp 65001 >nul
pushd "%~dp0.." || exit /b 1
set "PY=.venv\Scripts\python.exe"
set "CHECK=%~dp0check_env.py"
set "NEED_SETUP="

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
echo ===== 平台自测 =====
"%PY%" -X utf8 -m pytest -q
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" goto :done

echo.
echo ===== 全部四类测试套件 =====
"%PY%" -X utf8 -m testflow run all
set "CODE=%ERRORLEVEL%"

:done
popd
if not defined TESTFLOW_NO_PAUSE pause
endlocal & exit /b %CODE%
