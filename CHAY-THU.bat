@echo off
setlocal
title Dat vat tu - CHAY THU
cd /d "%~dp0"
set PYTHONUTF8=1
if exist ".venv\ok.txt" goto run

set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY python --version >nul 2>&1 && set "PY=python"
if not defined PY goto nopython

echo Dang cai dat lan dau, can internet, mat vai phut...
%PY% -m venv .venv || goto failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto failed
echo ok> ".venv\ok.txt"

:run
start "" /min cmd /c "timeout /t 4 /nobreak >nul & start http://localhost:8081"
".venv\Scripts\python.exe" chay_thu.py
echo.
echo Phan mem da dung. Neu co loi, chup man hinh nay gui cho nguoi quan tri.
pause
exit /b

:nopython
echo.
echo May nay chua co Python.
echo Tai tai https://www.python.org/downloads/ va nho tick "Add python.exe to PATH" khi cai.
echo Cai xong thi mo lai file nay.
pause
exit /b 1

:failed
echo.
echo Cai dat chua xong. Kiem tra internet hoac nho IT mo truy cap pypi.org, roi mo lai file nay.
pause
exit /b 1
