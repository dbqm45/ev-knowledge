@echo off
rem Uruchamia aplikacje (strona + MCP) i otwiera ja w przegladarce: wpisz  app  (Ctrl+C konczy).
set PYTHONUTF8=1
set PY=python
if exist "%~dp0.venv\Scripts\python.exe" set PY="%~dp0.venv\Scripts\python.exe"
%PY% "%~dp0tools\run_app.py" %*
