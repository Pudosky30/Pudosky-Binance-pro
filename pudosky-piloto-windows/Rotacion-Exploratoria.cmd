@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Ejecute primero Instalar-DEMO.cmd con Python 3.12.
  exit /b 1
)
if "%~1"=="" goto estado
".venv\Scripts\python.exe" exploracion_rotacion.py %*
exit /b %errorlevel%
:estado
".venv\Scripts\python.exe" exploracion_rotacion.py estado
exit /b %errorlevel%
