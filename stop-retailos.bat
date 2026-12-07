@echo off
rem RetailOS - stop the API, worker, web app and the local PostgreSQL started by start-retailos.bat.
setlocal
cd /d "%~dp0"
set "ROOT=%CD%"

echo [..] Closing RetailOS windows...
taskkill /FI "WINDOWTITLE eq RetailOS API :8000*" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq RetailOS worker*" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq RetailOS web :5173*" /T /F >nul 2>&1

if exist "%ROOT%\.devdata\pgdata\PG_VERSION" (
  echo [..] Stopping PostgreSQL...
  "%ROOT%\..\tools\pgsql\bin\pg_ctl.exe" -D "%ROOT%\.devdata\pgdata" -m fast stop >nul 2>&1
)
echo [ok] Stopped. Your data is kept in .devdata
endlocal
