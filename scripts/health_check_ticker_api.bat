@echo off
setlocal
rem =====================================================================
rem health_check_ticker_api.bat ^<ticker^> [YYYY-MM-DD]
rem
rem Health-checks the fundamentals ticker API (default
rem http://127.0.0.1:8000, override with env var TICKER_API_BASE):
rem   1. GET /health                       - is the service up?
rem   2. GET /api/v1/fundamentals/{ticker} - does it return data?
rem Prints [OK]/[ERROR] results to the console.
rem Exit codes: 0 = healthy + data returned
rem             1 = error (API down / 404 / 422 / 503 / 500)
rem             2 = usage error (no ticker given)
rem =====================================================================

if "%~1"=="" (
    echo Usage: %~nx0 ^<ticker^> [YYYY-MM-DD]
    echo   e.g. %~nx0 ADBE
    echo        %~nx0 AAPL 2026-12-01
    exit /b 2
)

set "TICKER=%~1"
set "DATEQ="
if not "%~2"=="" set "DATEQ=?date=%~2"
if defined TICKER_API_BASE (set "BASE=%TICKER_API_BASE%") else (set "BASE=http://127.0.0.1:8000")

set "HDR=%TEMP%\ticker_api_hdr_%RANDOM%.tmp"
set "BODY=%TEMP%\ticker_api_body_%RANDOM%.json"
set "BODYFILE=%BODY%"

echo [CHECK] API health: GET %BASE%/health ...
curl.exe -s -m 5 -D "%HDR%" -o NUL "%BASE%/health"
if errorlevel 1 goto :api_down
set "HCODE="
for /f "tokens=2" %%i in ('findstr /B /C:"HTTP/" "%HDR%" 2^>nul') do if not defined HCODE set "HCODE=%%i"
if not "%HCODE%"=="200" goto :health_bad
echo [OK] API is up (/health 200)

echo [CHECK] GET %BASE%/api/v1/fundamentals/%TICKER%%DATEQ% ...
curl.exe -s -m 10 -D "%HDR%" -o "%BODY%" "%BASE%/api/v1/fundamentals/%TICKER%%DATEQ%"
if errorlevel 1 goto :api_down
set "CODE="
for /f "tokens=2" %%i in ('findstr /B /C:"HTTP/" "%HDR%" 2^>nul') do if not defined CODE set "CODE=%%i"

if "%CODE%"=="200" goto :show_ok
if "%CODE%"=="404" goto :err_404
if "%CODE%"=="422" goto :err_422
if "%CODE%"=="503" goto :err_503
goto :err_other

:show_ok
echo [OK] Fundamentals returned for %TICKER%:
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$d = Get-Content $env:BODYFILE -Raw | ConvertFrom-Json; Write-Host ('  ticker         : ' + $d.ticker); Write-Host ('  analysis_date  : ' + $d.analysis_date); Write-Host ('  methodology    : ' + $d.methodology_version); Write-Host ('  quality_status : ' + $d.quality.quality_status); Write-Host ('  overall_pct    : ' + $d.quality.overall_percentile); Write-Host ('  screens        : ' + ($d.screens.matches -join ', '))"
if errorlevel 1 (
    echo [WARN] Could not parse JSON summary, raw response:
    type "%BODY%"
    echo.
)
set EXITCODE=0
goto :cleanup

:api_down
echo [ERROR] API unreachable at %BASE% - connection refused or timed out.
echo         Is the service running? Start it with:
echo           Start-ScheduledTask -TaskName FundamentalRanking-API
echo         or manually: python -m stock_fundamental serve-api --host 127.0.0.1 --port 8000
set EXITCODE=1
goto :cleanup

:health_bad
echo [ERROR] /health returned HTTP %HCODE% (expected 200).
set EXITCODE=1
goto :cleanup

:err_404
echo [ERROR] HTTP 404 - no ranking row for this ticker on that date:
type "%BODY%"
echo.
set EXITCODE=1
goto :cleanup

:err_422
echo [ERROR] HTTP 422 - invalid request ^(ticker must match ^[A-Za-z0-9.-]{1,12}, check date format YYYY-MM-DD^):
type "%BODY%"
echo.
set EXITCODE=1
goto :cleanup

:err_503
echo [ERROR] HTTP 503 - fundamentals database unavailable ^(daily pipeline writer lock, missing DB, or no snapshots^).
echo         Transient: retry after the Retry-After interval ^(300s^). Response:
type "%BODY%"
echo.
set EXITCODE=1
goto :cleanup

:err_other
echo [ERROR] Unexpected HTTP %CODE% from fundamentals endpoint. Response:
type "%BODY%"
echo.
set EXITCODE=1
goto :cleanup

:cleanup
del "%HDR%" "%BODY%" >nul 2>&1
exit /b %EXITCODE%
