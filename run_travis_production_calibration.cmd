@echo off
setlocal

set "PACT_REPO_ROOT=%~dp0"
set "PYTHONPATH=%PACT_REPO_ROOT%artifact"
set "PYTHONDONTWRITEBYTECODE=1"
set "PACT_MANIFEST=%PACT_REPO_ROOT%artifact\data\delay_pilot\main_workload_manifest.json"
set "PACT_PROFILE=%PACT_REPO_ROOT%artifact\data\delay_pilot\travis_historical_profile.json"
set "PACT_SCREENING=%PACT_REPO_ROOT%artifact\data\delay_pilot\run02\phase0_main\phase0_screening.json"
set "PACT_MICRO=%PACT_REPO_ROOT%artifact\data\delay_pilot\run01\micro\micro_pilot_validation.json"
set "PACT_CAPACITY=%PACT_REPO_ROOT%artifact\data\delay_pilot\run03\capacity_sweep\capacity_evidence.json"
set "PACT_MAIN_ROOT=%PACT_REPO_ROOT%artifact\data\delay_pilot\run03"

if not exist "%PACT_CAPACITY%" (
  echo Missing measured capacity evidence. Run run_travis_capacity_sweep.cmd first.
  exit /b 1
)

if not exist "%PACT_MAIN_ROOT%\main_design\pilot_design_main.json" (
  python -m src.delay_calibration.run_pilot main-design ^
    --manifest "%PACT_MANIFEST%" ^
    --capacity-evidence "%PACT_CAPACITY%" ^
    --output-root "%PACT_MAIN_ROOT%\main_design"
  if errorlevel 1 exit /b 1
)

python -m src.delay_calibration.run_pilot main-calibration ^
  --manifest "%PACT_MANIFEST%" ^
  --historical-profile "%PACT_PROFILE%" ^
  --screening "%PACT_SCREENING%" ^
  --micro-validation "%PACT_MICRO%" ^
  --capacity-evidence "%PACT_CAPACITY%" ^
  --output-root "%PACT_MAIN_ROOT%\main_calibration" ^
  --repetitions 3 ^
  --cmax-mode measured ^
  --max-heldout-relative-mae 0.20 ^
  --resume
if errorlevel 1 exit /b 1

python -m src.delay_calibration.run_pilot main-heldout ^
  --manifest "%PACT_MANIFEST%" ^
  --historical-profile "%PACT_PROFILE%" ^
  --screening "%PACT_SCREENING%" ^
  --micro-validation "%PACT_MICRO%" ^
  --capacity-evidence "%PACT_CAPACITY%" ^
  --calibration-lock "%PACT_MAIN_ROOT%\main_calibration\calibration_model_lock.json" ^
  --output-root "%PACT_MAIN_ROOT%\main_heldout" ^
  --repetitions 3 ^
  --resume
if errorlevel 1 exit /b 1

python -m src.delay_calibration.run_pilot finalize ^
  --manifest "%PACT_MANIFEST%" ^
  --historical-profile "%PACT_PROFILE%" ^
  --calibration-summary "%PACT_MAIN_ROOT%\main_calibration\main_calibration_pilot_summary.parquet" ^
  --heldout-summary "%PACT_MAIN_ROOT%\main_heldout\main_held_out_pilot_summary.parquet" ^
  --heldout-validation "%PACT_MAIN_ROOT%\main_heldout\main_held_out_pilot_validation.json" ^
  --capacity-evidence "%PACT_CAPACITY%" ^
  --calibration-lock "%PACT_MAIN_ROOT%\main_calibration\calibration_model_lock.json" ^
  --cmax-mode measured ^
  --max-heldout-relative-mae 0.20 ^
  --output "%PACT_MAIN_ROOT%\delay_parameters.json"
if errorlevel 1 exit /b 1

echo.
echo Final delay parameters are ready:
echo %PACT_MAIN_ROOT%\delay_parameters.json
exit /b 0
