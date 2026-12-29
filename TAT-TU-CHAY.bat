@echo off
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  echo Can quyen administrator, hay chon Yes o cua so vua hien.
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0may-chu.ps1" -Remove
pause
