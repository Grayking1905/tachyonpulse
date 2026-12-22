# Recreates both Python environments and installs frontend dependencies (Windows PowerShell).
# Requires uv and Node 24.15+.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

uv python install 3.15
# CPython 3.15 environment: runs the demo target and the Tachyon sampler (profiling.sampling).
uv venv .venv --python 3.15
uv pip install --python .venv\Scripts\python.exe starlette uvicorn "anyio<4.13"
# Stable environment: runs the FastAPI control plane (pydantic-core does not load on 3.15.0a6 yet).
uv venv .venv-backend --python 3.14
uv pip install --python .venv-backend\Scripts\python.exe -e ".\backend[dev]"
Push-Location frontend
try {
    npm.cmd ci
    if ($LASTEXITCODE -ne 0) { throw "Frontend installation failed" }
} finally { Pop-Location }
Write-Host "Done. See README.md for how to run."
