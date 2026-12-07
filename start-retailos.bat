@echo off
rem ---------------------------------------------------------------------------
rem  RetailOS - start everything for local use on this computer.
rem    start-retailos.bat           start (first run creates the database and a demo shop)
rem    start-retailos.bat nodemo    first run without demo data (the setup wizard opens instead)
rem  Stop with stop-retailos.bat.
rem ---------------------------------------------------------------------------
setlocal EnableExtensions
cd /d "%~dp0"
set "ROOT=%CD%"

set "PG_BIN=%ROOT%\..\tools\pgsql\bin"
set "PG_DATA=%ROOT%\.devdata\pgdata"
set "PG_LOG=%ROOT%\.devdata\postgres.log"
set "PG_PORT=5433"
set "PY=%ROOT%\backend\.venv\Scripts\python.exe"

set "RETAILOS_DATABASE_URL=postgresql+psycopg://retailos@localhost:%PG_PORT%/retailos"
set "RETAILOS_PG_BIN=%PG_BIN%"
set "RETAILOS_CORS=http://localhost:5173"
set "RETAILOS_PUBLIC_URL=http://localhost:5173"
set "PYTHONUTF8=1"

rem ---- checks ---------------------------------------------------------------
if not exist "%PG_BIN%\pg_ctl.exe" (
  echo [X] PostgreSQL binaries not found in "%PG_BIN%".
  goto :fail
)
if not exist "%PY%" (
  echo [X] Backend virtual environment missing. Run:
  echo     cd backend ^&^& py -3.14 -m venv .venv ^&^& .venv\Scripts\pip install -e ".[dev]"
  goto :fail
)
if not exist "%ROOT%\frontend\node_modules" (
  echo [..] Installing frontend packages...
  pushd "%ROOT%\frontend" && call npm install && popd || goto :fail
)

rem ---- database -------------------------------------------------------------
set "NEW_DB="
if not exist "%PG_DATA%\PG_VERSION" (
  echo [..] Creating local database cluster in .devdata ...
  if not exist "%ROOT%\.devdata" mkdir "%ROOT%\.devdata"
  "%PG_BIN%\initdb.exe" -D "%PG_DATA%" -U retailos -A trust -E UTF8 --locale=C >nul || goto :fail
  set "NEW_DB=1"
)

"%PG_BIN%\pg_ctl.exe" -D "%PG_DATA%" status >nul 2>&1
if errorlevel 1 (
  echo [..] Starting PostgreSQL on port %PG_PORT% ...
  "%PG_BIN%\pg_ctl.exe" -D "%PG_DATA%" -o "-p %PG_PORT%" -l "%PG_LOG%" -w start >nul || (
    echo [X] PostgreSQL did not start. See %PG_LOG%
    goto :fail
  )
) else (
  echo [ok] PostgreSQL already running.
)

if defined NEW_DB (
  "%PG_BIN%\createdb.exe" -h localhost -p %PG_PORT% -U retailos retailos || goto :fail
)

echo [..] Applying database migrations...
pushd "%ROOT%\backend"
"%PY%" -m alembic upgrade head || (popd & goto :fail)

if defined NEW_DB if /i not "%~1"=="nodemo" (
  echo [..] Loading a demo clothing shop - takes a minute the first time...
  "%PY%" -m app.seed --profile clothing --products 120 --days 30 --bills-per-day 10 || (popd & goto :fail)
  echo demo> "%ROOT%\.devdata\demo-data"
)
popd

rem ---- applications -----------------------------------------------------------
echo [..] Starting API, worker and web app (each in its own window)...
start "RetailOS API :8000" /D "%ROOT%\backend" cmd /k ""%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
start "RetailOS worker" /D "%ROOT%\backend" cmd /k ""%PY%" -m app.worker"
start "RetailOS web :5173" /D "%ROOT%\frontend" cmd /k "npm run dev"

echo [..] Waiting for the API...
set /a TRIES=0
:wait_api
curl.exe -s -o nul -f http://127.0.0.1:8000/api/v1/health && goto :wait_web
set /a TRIES+=1
if %TRIES% GEQ 60 (echo [X] API did not answer in 60 s - check its window. & goto :fail)
ping -n 2 127.0.0.1 >nul
goto :wait_api

:wait_web
echo [..] Waiting for the web app...
set /a TRIES=0
:wait_web_loop
curl.exe -s -o nul -f http://localhost:5173/ && goto :open
set /a TRIES+=1
if %TRIES% GEQ 60 (echo [X] Web app did not answer in 60 s - check its window. & goto :fail)
ping -n 2 127.0.0.1 >nul
goto :wait_web_loop

:open
start "" http://localhost:5173/
echo.
echo  RetailOS is running:  http://localhost:5173
echo  API docs:             http://127.0.0.1:8000/api/docs
if exist "%ROOT%\.devdata\demo-data" (
  echo  Demo sign-in:         admin / Admin1234  ^(PIN 1234^)   cashier: asha / Asha12345  ^(PIN 5678^)
)
echo  Stop everything with stop-retailos.bat
echo.
endlocal
exit /b 0

:fail
echo.
echo Start-up failed.
pause
endlocal
exit /b 1
