@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
  echo [启动失败] 未找到项目虚拟环境：
  echo %PYTHON%
  echo 请先按照 README.md 安装依赖。
  pause
  exit /b 1
)

echo Insight Agent 正在启动...
echo 访问地址: http://127.0.0.1:8000
echo 停止服务: 在此窗口按 Ctrl+C
"%PYTHON%" "%~dp0api\server.py"

if errorlevel 1 (
  echo.
  echo [运行结束] 服务异常退出，请查看上方错误信息。
  pause
)
