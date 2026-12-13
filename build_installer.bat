@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

echo ========================================
echo  棱声 · 打包安装包（不含无限画布）
echo ========================================
echo.

python -c "import sys; print(sys.version)" || (
    echo [失败] 未找到 Python。请先安装 Python 3.10+ 并加入 PATH。
    pause
    exit /b 1
)

echo [检查] 校验前端资源版本号与应用版本号一致性...
python packaging\version_guard.py check
if errorlevel 1 (
    echo [失败] 版本号校验不通过，按上面列出的问题修复后重试：
    echo         python packaging\version_guard.py sync     —— 对齐漂移
    echo         python packaging\version_guard.py bump     —— 发布前统一提升
    pause
    exit /b 1
)
echo.

echo [1/5] 安装打包依赖...
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt -r requirements-local-dub.txt pyinstaller pillow playwright
if errorlevel 1 (
    echo [失败] 依赖安装失败。
    pause
    exit /b 1
)

echo [2/5] 生成图标...
python packaging\make_icon.py
if errorlevel 1 (
    echo [失败] 图标生成失败。
    pause
    exit /b 1
)

echo [3/5] PyInstaller 打包程序本体（可能需要几分钟）...
python -m PyInstaller --noconfirm --clean packaging\lipsync.spec
if errorlevel 1 (
    echo [失败] PyInstaller 打包失败，请查看上方日志。
    pause
    exit /b 1
)

if not exist "dist\YanyiStudio\YanyiStudio.exe" (
    echo [失败] 未找到 dist\YanyiStudio\YanyiStudio.exe
    pause
    exit /b 1
)

echo [4/5] 编译安装包...
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if "%ISCC%"=="" (
    echo [警告] 未找到 Inno Setup 6，将只保留绿色版目录：dist\YanyiStudio
    echo 安装 Inno Setup 后再运行本脚本即可生成「棱声-安装包.exe」
    echo 绿色版也可直接双击 YanyiStudio.exe 使用。
    pause
    exit /b 0
)

"%ISCC%" packaging\setup.iss
if errorlevel 1 (
    echo [失败] Inno Setup 编译失败。
    pause
    exit /b 1
)

echo [5/5] 完成。
echo.
echo 安装包：
dir /b dist\棱声-安装包*.exe 2>nul
echo.
echo 把「棱声-安装包.exe」拷给别人，安装后桌面会有「棱声」快捷方式，双击即可使用。
pause
