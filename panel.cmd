@echo off
rem Yerel panel. Secenekli menu: .\panel.cmd   Dogrudan acmak: .\panel.cmd bist, demo veya abd
setlocal
set "PYTHONPATH=%~dp0"
set PYTHONUTF8=1
chcp 65001 >nul
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Sanal ortam bulunamadi. Once docs\development\windows-setup.md adimlarini uygulayin.
  if "%~1"=="" pause
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -c "import streamlit, plotly" 2>nul
if errorlevel 1 (
  echo Panel paketleri kurulu degil. Kurulum komutu docs\panel\kullanim.md dosyasinda.
  if "%~1"=="" pause
  exit /b 1
)
if "%~1"=="" (
  "%~dp0.venv\Scripts\python.exe" -m qlib_bist.dashboard menu
  exit /b
)
"%~dp0.venv\Scripts\python.exe" -m qlib_bist.dashboard %*
exit /b %ERRORLEVEL%
