@echo off
rem Clipss Pro - Windows cift tikla baslatici
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
echo.
echo Sunucu kapandi. Kapatmak icin bir tusa basin.
pause >nul
