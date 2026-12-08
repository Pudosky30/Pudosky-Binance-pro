@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Ejecute primero Instalar-DEMO.cmd con Python 3.12.
  exit /b 1
)
if "%~1"=="" goto iniciar
".venv\Scripts\python.exe" pudosky.py %*
exit /b %errorlevel%
:iniciar
".venv\Scripts\python.exe" pudosky.py iniciar
exit /b %errorlevel%
