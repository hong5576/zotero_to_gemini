@echo off
chcp 65001 >nul
setlocal

echo ========================================================
echo       Zotero 知识库导出工具 (V11 终极版)
echo ========================================================
echo.

:: 1. 检查 Python
python --version >nul 2>&1
if %errorlevel% neq 0 goto :NoPython

:: 2. 检查依赖
echo Info: 检查依赖库...
python -c "import bs4" >nul 2>&1
if %errorlevel% neq 0 goto :InstallDep

goto :RunScript

:InstallDep
echo Info: 正在安装 beautifulsoup4...
pip install beautifulsoup4
if %errorlevel% neq 0 goto :InstallFail
goto :RunScript

:RunScript
echo.
echo Info: 运行 Python 脚本 (v11)...
echo --------------------------------------------------------

if exist "zotero_to_gemini_v11.py" (
    python "zotero_to_gemini_v11.py"
) else (
    echo Error: 找不到文件 'zotero_to_gemini_v11.py'。
    pause
    exit /b
)
goto :End

:NoPython
echo Error: 未检测到 Python，请先安装。
pause
exit /b

:InstallFail
echo Error: 依赖库安装失败。
pause
exit /b

:End
echo.
echo --------------------------------------------------------
echo 执行完毕。
pause