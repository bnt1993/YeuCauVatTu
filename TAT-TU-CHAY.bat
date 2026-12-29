@echo off
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  echo Bam chuot phai vao file nay va chon "Run as administrator".
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0may-chu.ps1" -Remove
pause
