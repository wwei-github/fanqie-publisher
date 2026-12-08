@echo off
setlocal
cd /d "%~dp0"

REM WebView 界面（React + Arco）。Tk 版 run.bat 仍然可用。
REM Windows 上 pywebview 需要 WebView2 Runtime：Windows 10/11 通常已预装，
REM 缺失时 pywebview 会直接报错，下面给出中文安装指引而不是留一个白屏。

set "LOGFILE=%TEMP%\fanqie_web_launcher.log"

set "PYEXE="
where py >nul 2>nul && set "PYEXE=py"
if not defined PYEXE where python >nul 2>nul && set "PYEXE=python"
if not defined PYEXE (
    echo [ERROR] Python not found. Install Python 3.10+ and check "Add to PATH".
    echo         Download: https://www.python.org/downloads/
    pause
    exit /b 1
)

%PYEXE% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.10+ is required ^(found an older version^).
    pause
    exit /b 1
)

%PYEXE% -c "import playwright" >nul 2>nul
if errorlevel 1 (
    echo [*] Installing dependencies...
    %PYEXE% -m pip install -r requirements.txt || goto :pipfail
)

%PYEXE% -c "import webview" >nul 2>nul
if errorlevel 1 (
    echo [*] Installing pywebview...
    %PYEXE% -m pip install pywebview || goto :pipfail
)

if not exist "web\dist\index.html" (
    echo [ERROR] 前端尚未构建：找不到 web\dist\index.html
    echo         开发者在 web\ 目录下执行： npm install ^&^& npm run build
    pause
    exit /b 1
)

%PYEXE% -m playwright install chromium >nul 2>nul

%PYEXE% fanqie_web.py %*
set "EXITCODE=%errorlevel%"

if %EXITCODE% neq 0 (
    echo.
    echo [Program exited abnormally, code %EXITCODE%]
    echo   Windows 上若提示 WebView2 缺失，请安装 Microsoft Edge WebView2 Runtime：
    echo   https://developer.microsoft.com/microsoft-edge/webview2/
    pause
)
exit /b %EXITCODE%

:pipfail
echo [!] pip install failed
pause
exit /b 1
