@echo off
rem Sanal portfoy botu. Ornek: .\bot.cmd durum
setlocal
set "PYTHONPATH=%~dp0"
set PYTHONUTF8=1
chcp 65001 >nul
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Sanal ortam bulunamadi. Once docs\development\windows-setup.md adimlarini uygulayin.
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -m qlib_bist.paper_trading %*
exit /b %ERRORLEVEL%
