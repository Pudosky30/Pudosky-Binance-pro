@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PUDOSKY_PY_CHECK=import sys; raise SystemExit(sys.version_info < (3, 10))"
py -3 -c "%PUDOSKY_PY_CHECK%" >nul 2>&1
if not errorlevel 1 goto usar_py
python -c "%PUDOSKY_PY_CHECK%" >nul 2>&1
if not errorlevel 1 goto usar_python
echo PUDOSKY requiere Python 3.10 o posterior para Windows.
echo Instala Python desde https://www.python.org/downloads/windows/ y vuelve a abrir este archivo.
pause
popd
exit /b 1

:usar_py
py -3 windows_launcher.py %*
goto fin

:usar_python
python windows_launcher.py %*

:fin
set "PUDOSKY_EXIT=%ERRORLEVEL%"
if not "%PUDOSKY_EXIT%"=="0" pause
popd
exit /b %PUDOSKY_EXIT%
