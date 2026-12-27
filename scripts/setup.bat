@echo off
setlocal EnableExtensions
chcp 65001 >nul
pushd "%~dp0.." || exit /b 1
set "PY=.venv\Scripts\python.exe"
set "CHECK=%~dp0check_env.py"

rem 1) 找到可用的 Python 3.10+（优先 python，其次 py 启动器）
set "PYTHON_CMD="
python "%CHECK%" --base --quiet >nul 2>nul
if not errorlevel 1 set "PYTHON_CMD=python"
if not defined PYTHON_CMD (
  py -3 "%CHECK%" --base --quiet >nul 2>nul
  if not errorlevel 1 set "PYTHON_CMD=py -3"
)
if not defined PYTHON_CMD (
  echo 未找到 Python 3.10 或更高版本。
  echo 请先安装 Python 3.10+ 并在安装时勾选 "Add python.exe to PATH"：
  echo   https://www.python.org/downloads/windows/
  goto :fail
)

rem 2) 已有 .venv 若来自旧电脑或已损坏（解释器起不来），自动删除并重建
if exist "%PY%" (
  "%PY%" "%CHECK%" --base --quiet >nul 2>nul
  if errorlevel 1 (
    echo [1/3] 检测到不可用的旧虚拟环境（可能由旧电脑拷来），正在重建 ...
    rmdir /s /q ".venv"
  )
)
if exist "%PY%" (
  "%PY%" "%CHECK%" --deps --quiet >nul 2>nul
  if errorlevel 1 echo [1/3] 复用已有虚拟环境，稍后补齐依赖 ...
)
if not exist "%PY%" (
  echo [1/3] 创建虚拟环境 .venv ...
  %PYTHON_CMD% -m venv .venv
  if errorlevel 1 (
    echo 创建虚拟环境失败。请确认 Python 3.10+ 可用，且当前目录可写。
    goto :fail
  )
)
if not exist "%PY%" (
  echo 创建虚拟环境后仍未找到 .venv\Scripts\python.exe，已停止。
  goto :fail
)

echo [2/3] 安装或更新依赖（首次需要联网）...
if defined PIP_INDEX_URL (
  "%PY%" -m pip install --disable-pip-version-check -r requirements.txt
) else (
  "%PY%" -m pip install --disable-pip-version-check -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn
)
if errorlevel 1 (
  echo 默认安装源失败，尝试备用源（可能较慢）...
  if defined PIP_INDEX_URL (
    "%PY%" -m pip install --disable-pip-version-check -r requirements.txt -i https://pypi.org/simple
  ) else (
    "%PY%" -m pip install --disable-pip-version-check -r requirements.txt
  )
  if errorlevel 1 (
    echo.
    echo 依赖安装失败。请检查网络后重新运行本脚本。
    goto :fail
  )
)

echo [3/3] 验证环境 ...
"%PY%" "%CHECK%" --deps --quiet
if errorlevel 1 (
  echo 依赖导入验证失败。请重新运行本脚本，或删除 .venv 文件夹后再试。
  goto :fail
)
"%PY%" -X utf8 -m testflow doctor
if errorlevel 1 (
  echo 依赖已安装，但环境自检未全部通过。请查看上方提示（最常见：缺少 Edge/Chrome，可执行下方命令安装 Playwright 浏览器）。
  echo   "%PY%" -m playwright install chromium
)

echo.
echo 环境准备完成。下一步：
echo   scripts\start.bat      启动 Web 控制台（缺少环境时会自动调用本脚本）
echo   scripts\test-all.bat   运行平台自测与四类内置套件
popd
if not defined TESTFLOW_NO_PAUSE pause
endlocal & exit /b 0

:fail
popd
if not defined TESTFLOW_NO_PAUSE pause
endlocal & exit /b 1
