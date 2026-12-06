@echo off
rem Generuje przegladarke wiedzy i otwiera ja w przegladarce: wpisz  site  (albo kliknij dwa razy).
set PYTHONUTF8=1
set PY=python
if exist "%~dp0.venv\Scripts\python.exe" set PY="%~dp0.venv\Scripts\python.exe"
%PY% "%~dp0tools\open_site.py" %*
