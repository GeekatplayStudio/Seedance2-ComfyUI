@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

echo [1/4] Preparing Python virtual environment...
if exist ".venv\Scripts\python.exe" (
  echo Found existing .venv
) else (
  py -3 -m venv .venv >nul 2>&1
  if errorlevel 1 (
    python -m venv .venv >nul 2>&1
    if errorlevel 1 (
      echo ERROR: Could not create Python virtual environment.
      echo Install Python 3.10+ and ensure py or python is on PATH.
      exit /b 1
    )
  )
  echo Created .venv
)

echo [2/4] Activating virtual environment...
call ".venv\Scripts\activate.bat"
if errorlevel 1 (
  echo ERROR: Failed to activate virtual environment.
  exit /b 1
)

echo [3/4] Upgrading pip...
python -m pip install --upgrade pip
if errorlevel 1 (
  echo ERROR: pip upgrade failed.
  exit /b 1
)

echo [4/4] Installing dependencies from requirements.txt...
pip install -r requirements.txt
if errorlevel 1 (
  echo ERROR: Dependency installation failed.
  exit /b 1
)

echo.
echo Geekatplay Studio install complete.
echo Restart ComfyUI to load Geekatplay Studio AtlasCloud Seedance nodes.
exit /b 0
