@echo off
setlocal

set "PACT_REPO_ROOT=%~dp0"
set "PYTHONPATH=%PACT_REPO_ROOT%artifact"
set "PYTHONDONTWRITEBYTECODE=1"
set "PACT_MANIFEST=%PACT_REPO_ROOT%artifact\data\delay_pilot\main_workload_manifest_run04.json"
set "PACT_PROFILE=%PACT_REPO_ROOT%artifact\data\delay_pilot\travis_historical_profile.json"
set "PACT_MICRO=%PACT_REPO_ROOT%artifact\data\delay_pilot\run01\micro\micro_pilot_validation.json"
set "PACT_CAPACITY=%PACT_REPO_ROOT%artifact\data\delay_pilot\run03\capacity_sweep\capacity_evidence.json"
set "PACT_SOURCE_CAL=%PACT_REPO_ROOT%artifact\data\delay_pilot\run03\main_calibration"
set "PACT_RUN04=%PACT_REPO_ROOT%artifact\data\delay_pilot\run04"
set "PACT_SCREENING=%PACT_RUN04%\phase0_main_v2\phase0_screening.json"
set "PACT_LOCK=%PACT_RUN04%\main_calibration\calibration_model_lock.json"

if not exist "%PACT_CAPACITY%" (
  echo Missing run03 capacity evidence.
  exit /b 1
)
if not exist "%PACT_SOURCE_CAL%\main_calibration_pilot_summary.parquet" (
  echo Missing run03 calibration summary.
  exit /b 1
)
if not exist "%PACT_REPO_ROOT%artifact\data\delay_pilot\repository_cache_complete\pika__pika.git\HEAD" (
  echo Missing offline pika repository cache.
  exit /b 1
)
if not exist "%PACT_REPO_ROOT%artifact\data\delay_pilot\repository_cache_complete\inveniosoftware__dictdiffer.git\HEAD" (
  echo Missing offline dictdiffer repository cache.
  exit /b 1
)

if not exist "%PACT_SCREENING%" (
  python -m src.delay_calibration.run_pilot screen ^
    --manifest "%PACT_MANIFEST%" ^
    --output-root "%PACT_RUN04%\phase0_main_v2" ^
    --repetitions 3 ^
    --warmup
  if errorlevel 1 exit /b 1
)

if not exist "%PACT_LOCK%" (
  python -m src.delay_calibration.run_pilot relock-calibration ^
    --manifest "%PACT_MANIFEST%" ^
    --historical-profile "%PACT_PROFILE%" ^
    --screening "%PACT_SCREENING%" ^
    --micro-validation "%PACT_MICRO%" ^
    --capacity-evidence "%PACT_CAPACITY%" ^
    --calibration-summary "%PACT_SOURCE_CAL%\main_calibration_pilot_summary.parquet" ^
    --calibration-validation "%PACT_SOURCE_CAL%\main_calibration_pilot_validation.json" ^
    --superseded-lock "%PACT_SOURCE_CAL%\calibration_model_lock.json" ^
    --max-heldout-relative-mae 0.20 ^
    --output "%PACT_LOCK%"
  if errorlevel 1 exit /b 1
)

python -m src.delay_calibration.run_pilot main-heldout ^
  --manifest "%PACT_MANIFEST%" ^
  --historical-profile "%PACT_PROFILE%" ^
  --screening "%PACT_SCREENING%" ^
  --micro-validation "%PACT_MICRO%" ^
  --capacity-evidence "%PACT_CAPACITY%" ^
  --calibration-lock "%PACT_LOCK%" ^
  --output-root "%PACT_RUN04%\main_heldout" ^
  --repetitions 3 ^
  --resume
if errorlevel 1 exit /b 1

if exist "%PACT_RUN04%\delay_parameters.json" (
  echo Refusing to overwrite the existing run04 finalization artifact.
  echo %PACT_RUN04%\delay_parameters.json
  exit /b 1
)

python -m src.delay_calibration.run_pilot finalize ^
  --manifest "%PACT_MANIFEST%" ^
  --historical-profile "%PACT_PROFILE%" ^
  --calibration-summary "%PACT_SOURCE_CAL%\main_calibration_pilot_summary.parquet" ^
  --heldout-summary "%PACT_RUN04%\main_heldout\main_held_out_pilot_summary.parquet" ^
  --heldout-validation "%PACT_RUN04%\main_heldout\main_held_out_pilot_validation.json" ^
  --capacity-evidence "%PACT_CAPACITY%" ^
  --calibration-lock "%PACT_LOCK%" ^
  --cmax-mode measured ^
  --max-heldout-relative-mae 0.20 ^
  --output "%PACT_RUN04%\delay_parameters.json"
if errorlevel 1 exit /b 1

echo.
echo Run04 confirmatory delay parameters are FINAL:
echo %PACT_RUN04%\delay_parameters.json
exit /b 0
