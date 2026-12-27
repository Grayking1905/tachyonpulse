# Runs every benchmark, one after another, and stores raw results in benchmarks/results/<date>/.
# Usage (repo root): .\benchmarks\run_all.ps1
# Takes about 20 minutes. Close other heavy programs first.
param([string]$Date = (Get-Date -Format "yyyy-MM-dd"), [int]$Pairs = 10, [int]$Seconds = 6)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$py = ".venv-backend\Scripts\python.exe"
$out = "benchmarks\results\$Date"
New-Item -ItemType Directory -Force $out | Out-Null

function Check($name) { if ($LASTEXITCODE -ne 0) { throw "$name failed with exit code $LASTEXITCODE" } }

function Machine {
    $os = Get-CimInstance Win32_OperatingSystem
    $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
    [ordered]@{ time = (Get-Date -Format o); cpu = $cpu.Name.Trim(); logical_cores = $cpu.NumberOfLogicalProcessors
        cpu_load_percent = $cpu.LoadPercentage; ram_gb = [math]::Round($os.TotalVisibleMemorySize / 1MB, 2)
        free_gb = [math]::Round($os.FreePhysicalMemory / 1MB, 2) }
}

$before = Machine
Write-Host "== components"; & $py benchmarks\components.py --out "$out\components.json"; Check "components"
Write-Host "== flame layout"; node benchmarks\flame_layout.mjs "results\$Date\flame_layout.json"; Check "flame layout"
Write-Host "== routes"; & $py benchmarks\routes.py --seconds 10 --out "$out\routes.json"; Check "routes"

foreach ($mode in "async", "threads") {
    foreach ($rate in 500, 1000, 2000) {
        Write-Host "== paired $mode $rate Hz"
        # paired.py always writes results\<mode>-<rate>.json; keep any older file untouched.
        $target = "benchmarks\results\$mode-$rate.json"
        $backup = "$target.bak"
        if (Test-Path $target) { Move-Item $target $backup -Force }
        try {
            & $py benchmarks\paired.py --pairs $Pairs --seconds $Seconds --rate $rate --mode $mode
            Check "paired $mode $rate"
            Move-Item $target "$out\paired-$mode-$rate.json" -Force
        } finally {
            if (Test-Path $backup) { Move-Item $backup $target -Force }
        }
    }
}
foreach ($mode in "async", "threads") {
    Write-Host "== paired CPU-bound $mode"
    & $py benchmarks\paired.py --pairs $Pairs --seconds $Seconds --mode $mode --paths /json --out "$out\paired-cpu-$mode-1000.json"
    Check "paired cpu $mode"
}
foreach ($kind in "spin", "timer") {
    Write-Host "== control $kind"
    & $py benchmarks\control.py --kind $kind --pairs $Pairs --seconds $Seconds --out "$out\control-$kind.json"
    Check "control $kind"
}
@{ before = $before; after = (Machine) } | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 "$out\machine.json"
Write-Host "Done: $out"
