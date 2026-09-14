@echo off
setlocal

set "PACT_REPO_ROOT=%~dp0"
set "PYTHONPATH=%PACT_REPO_ROOT%artifact"
set "PYTHONDONTWRITEBYTECODE=1"

python -m src.delay_calibration.run_pilot capacity-sweep ^
  --manifest "%PACT_REPO_ROOT%artifact\data\delay_pilot\main_workload_manifest.json" ^
  --historical-profile "%PACT_REPO_ROOT%artifact\data\delay_pilot\travis_historical_profile.json" ^
  --screening "%PACT_REPO_ROOT%artifact\data\delay_pilot\run02\phase0_main\phase0_screening.json" ^
  --micro-validation "%PACT_REPO_ROOT%artifact\data\delay_pilot\run01\micro\micro_pilot_validation.json" ^
  --capacity-preregistration "%PACT_REPO_ROOT%artifact\data\delay_pilot\run03\capacity_design_v2\capacity_sweep_execution_config.json" ^
  --output-root "%PACT_REPO_ROOT%artifact\data\delay_pilot\run03\capacity_sweep" ^
  --repetitions 3 ^
  --saturation-improvement-threshold 0.10 ^
  --resume

if errorlevel 1 (
  echo.
  echo Capacity sweep did not produce conclusive measured evidence.
  exit /b 1
)

echo.
echo Capacity evidence is ready:
echo %PACT_REPO_ROOT%artifact\data\delay_pilot\run03\capacity_sweep\capacity_evidence.json
exit /b 0
