@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  py -3.12 -c "import struct; raise SystemExit(struct.calcsize('P') != 8)"
  if errorlevel 1 goto python_required
  py -3.12 -m venv .venv
  if errorlevel 1 goto failed
)
"%PY%" -c "import sys,struct; raise SystemExit(sys.version_info[:2] != (3,12) or struct.calcsize('P') != 8)"
if errorlevel 1 goto python_required
"%PY%" -c "import numpy,pandas,talib,winloop; from importlib.metadata import version; raise SystemExit(version('freqtrade') != '2026.11' or version('ccxt') != '4.5.96')"
if errorlevel 1 (
  "%PY%" -m pip install --disable-pip-version-check --only-binary=:all: --find-links vendor -r requirements-windows.lock
  if errorlevel 1 goto failed
  "%PY%" -m pip check
  if errorlevel 1 goto failed
  "%PY%" -c "import numpy,pandas,talib,winloop"
  if errorlevel 1 goto failed
)
if "%~1"=="" goto panel
"%PY%" exploracion_rotacion.py %*
if errorlevel 1 goto failed
exit /b 0

:panel
"%PY%" exploracion_rotacion.py panel
if errorlevel 2 goto blocked
if errorlevel 1 goto failed
exit /b 0

:blocked
echo.
echo Revisa el diagnostico en estado-rotacion-exploratoria\piloto-motor.log.
pause
exit /b 2

:python_required
echo Instala Python 3.12 de 64 bits con el lanzador py.
echo Si .venv usa otra version, renombra solo .venv y vuelve a ejecutar este archivo.
pause
exit /b 1

:failed
echo.
echo El piloto necesita revision. Consulta el error de arriba o piloto-motor.log.
pause
exit /b 1
