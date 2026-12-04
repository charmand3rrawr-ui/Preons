@echo off
rem Double-click to start. Needs Python 3.9+ from python.org.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (py -3 nomos_dashboard.py %*) else (python nomos_dashboard.py %*)
if errorlevel 1 pause
