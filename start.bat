@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "PYTHON_BIN="
set "LUMINA_PORT=8787"
set "XHS_MCP_PORT=18060"
set "FB_MCP_PORT=18070"

if not defined XHS_MCP_DIR set "XHS_MCP_DIR=%CD%\tools\xiaohongshu_mcp"
if not defined XHS_MCP_EXE set "XHS_MCP_EXE=%XHS_MCP_DIR%\xiaohongshu-mcp.exe"
set "FB_MCP_SCRIPT=%CD%\tools\facebook_mcp\facebook_mcp.py"

if exist "C:\Users\%USERNAME%\AppData\Local\Programs\Python\Python312\python.exe" set "PYTHON_BIN=C:\Users\%USERNAME%\AppData\Local\Programs\Python\Python312\python.exe"
if not defined PYTHON_BIN if exist "C:\Users\%USERNAME%\AppData\Local\Programs\Python\Python311\python.exe" set "PYTHON_BIN=C:\Users\%USERNAME%\AppData\Local\Programs\Python\Python311\python.exe"
if not defined PYTHON_BIN (
  py -3 --version >nul 2>&1
  if not errorlevel 1 set "PYTHON_BIN=py -3"
)
if not defined PYTHON_BIN (
  python --version >nul 2>&1
  if not errorlevel 1 set "PYTHON_BIN=python"
)

if not defined PYTHON_BIN (
  echo [ERROR] Python 3 was not found. Please install Python 3.11 or 3.12 and try again.
  pause
  exit /b 1
)

echo ========================================
echo LUMINA Jewelry Studio startup
echo ========================================
echo.

where powershell >nul 2>&1
if errorlevel 1 (
  echo [ERROR] PowerShell was not found.
  pause
  exit /b 1
)

echo [1/4] Checking Xiaohongshu MCP service...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $client = [Net.Sockets.TcpClient]::new(); $iar = $client.BeginConnect('127.0.0.1', %XHS_MCP_PORT%, $null, $null); if ($iar.AsyncWaitHandle.WaitOne(600)) { $client.EndConnect($iar); $client.Close(); exit 0 }; $client.Close(); exit 1 } catch { exit 1 }"
if errorlevel 1 (
  if not exist "%XHS_MCP_EXE%" (
    echo [WARN] Xiaohongshu MCP executable was not found:
    echo        %XHS_MCP_EXE%
    echo        Put xiaohongshu-mcp.exe into tools\xiaohongshu_mcp
    echo        or set XHS_MCP_DIR / XHS_MCP_EXE before running this script.
    echo.
  ) else (
    echo       Starting Xiaohongshu MCP on http://127.0.0.1:%XHS_MCP_PORT%
    start "xiaohongshu-mcp" /D "%XHS_MCP_DIR%" /min "%XHS_MCP_EXE%" -port ":%XHS_MCP_PORT%"
    timeout /t 3 /nobreak >nul
  )
) else (
  echo       Xiaohongshu MCP is already running.
)

echo [2/4] Checking Facebook MCP service...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $client = [Net.Sockets.TcpClient]::new(); $iar = $client.BeginConnect('127.0.0.1', %FB_MCP_PORT%, $null, $null); if ($iar.AsyncWaitHandle.WaitOne(600)) { $client.EndConnect($iar); $client.Close(); exit 0 }; $client.Close(); exit 1 } catch { exit 1 }"
if errorlevel 1 (
  if not exist "%FB_MCP_SCRIPT%" (
    echo [WARN] Facebook MCP script was not found:
    echo        %FB_MCP_SCRIPT%
    echo        Facebook MCP mode will be unavailable until this service is installed.
    echo.
  ) else (
    echo       Starting Facebook MCP on http://127.0.0.1:%FB_MCP_PORT%
    start "facebook-mcp" /min %PYTHON_BIN% "%FB_MCP_SCRIPT%" --port %FB_MCP_PORT%
    timeout /t 2 /nobreak >nul
  )
) else (
  echo       Facebook MCP is already running.
)

echo [3/4] Checking LUMINA service...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $client = [Net.Sockets.TcpClient]::new(); $iar = $client.BeginConnect('127.0.0.1', %LUMINA_PORT%, $null, $null); if ($iar.AsyncWaitHandle.WaitOne(600)) { $client.EndConnect($iar); $client.Close(); exit 0 }; $client.Close(); exit 1 } catch { exit 1 }"
if errorlevel 1 (
  echo       Starting LUMINA on http://127.0.0.1:%LUMINA_PORT%
) else (
  echo       LUMINA already appears to be running.
  echo [4/4] Opening browser...
  start "" "http://127.0.0.1:%LUMINA_PORT%"
  echo.
  echo All available services are running.
  pause
  exit /b 0
)

echo [4/4] Opening browser...
start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 2; Start-Process 'http://127.0.0.1:%LUMINA_PORT%'"

echo.
echo Services:
echo   LUMINA:          http://127.0.0.1:%LUMINA_PORT%
echo   Xiaohongshu MCP: http://127.0.0.1:%XHS_MCP_PORT%
echo   Facebook MCP:    http://127.0.0.1:%FB_MCP_PORT%
echo.
echo Keep this window open while using LUMINA.
echo Press Ctrl+C to stop LUMINA. MCP services run in their own minimized windows.
echo.

%PYTHON_BIN% server.py

echo.
echo LUMINA stopped. Review the message above, then press any key to close.
pause >nul
