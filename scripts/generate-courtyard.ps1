#!/usr/bin/env pwsh
# PowerShell wrapper around the `eedesignfootprints-courtyard` console script installed by
# `pip install -e .` into ../.venv. Forwards all args to the entry point so
# users can run `./scripts/generate-courtyard.ps1 <folder> -o 0.3` without
# manually activating the venv.

$ErrorActionPreference = "Stop"

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here

$entry = $null
foreach ($rel in @(".venv/Scripts/eedesignfootprints-courtyard.exe", ".venv/bin/eedesignfootprints-courtyard")) {
    $candidate = Join-Path $root $rel
    if (Test-Path $candidate) { $entry = $candidate; break }
}

if (-not $entry) {
    Write-Error "eedesignfootprints-courtyard not found under $root/.venv. Run from $root :`n    python -m venv .venv`n    .venv/Scripts/pip install -e .   # Windows`n    .venv/bin/pip install -e .       # Linux/mac"
    exit 1
}

& $entry @args
exit $LASTEXITCODE
