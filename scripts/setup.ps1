# Recreates both Python environments and installs frontend dependencies (Windows PowerShell).
# Requires Node 24.15+ and a uv release that knows CPython 3.15.3 (December 2026 or later: `uv self update`).
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

function Run([string]$what, [scriptblock]$cmd) {
    & $cmd
    if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" }
}

Run "Installing CPython 3.15.3 (if this fails, run: uv self update)" { uv python install 3.15.3 3.14 }
# CPython 3.15 environment: the PID attachment engine (Tachyon), the FastAPI demo target, and the
# whole backend, so `.venv\Scripts\tachyonpulse.exe` is a Python 3.15 CLI.
Run "Creating .venv" { uv venv .venv --python 3.15.3 }
Run "Installing the backend into .venv" { uv pip install --python .venv\Scripts\python.exe -e ".\backend[dev]" }
# Second environment on 3.14: the same API, CLI and tests on a stable interpreter (CI uses it).
Run "Creating .venv-backend" { uv venv .venv-backend --python 3.14 }
Run "Installing the backend into .venv-backend" { uv pip install --python .venv-backend\Scripts\python.exe -e ".\backend[dev]" }
Run "Checking the sampler" { .venv\Scripts\python.exe backend\tachyonpulse\samplers\tachyon_agent.py check }
Push-Location frontend
try {
    npm.cmd ci
    if ($LASTEXITCODE -ne 0) { throw "Frontend installation failed" }
} finally { Pop-Location }
Write-Host "Done. See README.md for how to run."
