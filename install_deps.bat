@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

echo 正在创建虚拟环境并安装依赖...
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 (
        echo.
        echo [失败] 创建虚拟环境失败，请确认已安装 Python 3.9+ 并加入 PATH。
        pause
        exit /b 1
    )
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
    echo.
    echo [失败] 升级 pip 失败，请检查网络后重试。
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [失败] 依赖安装失败，请根据上方错误信息处理后重试。
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements-local-dub.txt
if errorlevel 1 (
    echo.
    echo [失败] 配音线路依赖安装失败，请根据上方错误信息处理后重试。
    pause
    exit /b 1
)
echo.
echo 安装完成。接下来双击「启动.bat」即可打开程序。
echo 请到「设置 · 配音线路」填写 DashScope / DeepSeek / Azure 密钥。
pause
