# run from c:\jarvis in powershell:  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
# creates .venv, installs dev tools, runs the smoke test. safe to re-run.

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path ".venv")) {
    Write-Host "creating virtual environment (.venv)"
    py -3.11 -m venv .venv
}

& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
& .\.venv\Scripts\python.exe -m pytest -q
& .\.venv\Scripts\python.exe scripts\check_env.py
