# SpikeSort Studio — one-click setup on Windows
# Run in PowerShell from wherever you want the app installed:
#   powershell -ExecutionPolicy Bypass -File setup_pc.ps1
# It clones (or updates) the repo, creates a venv, installs everything, and runs the synthetic test.
$ErrorActionPreference = "Stop"
$RepoUrl = "https://github.com/huhugyto177-hub/spikesort-studio.git"
$Dir = Join-Path (Get-Location) "spikesort-studio"

function Need($cmd, $hint) {
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { Write-Host "MISSING: $cmd — $hint" -ForegroundColor Red; exit 1 }
}
Need "git" "Install Git from https://git-scm.com/download/win then re-run."
Need "python" "Install Python 3.11+ from https://python.org (check 'Add python.exe to PATH') then re-run."
python -c "import sys; assert sys.version_info >= (3,10), sys.version" 2>$null
if ($LASTEXITCODE -ne 0) { Write-Host "Python 3.10+ required." -ForegroundColor Red; exit 1 }

if (Test-Path $Dir) { Write-Host "Updating existing install..."; Set-Location $Dir; git pull }
else { Write-Host "Cloning SpikeSort Studio..."; git clone $RepoUrl $Dir; Set-Location $Dir }

if (-not (Test-Path ".venv")) { python -m venv .venv }
& .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[full]"
# Optional, GPU only (Neuropixels/Kilosort4): pip install kilosort

Write-Host "`nRunning synthetic smoke test..." -ForegroundColor Green
$env:PYTHONPATH = "src"
python -m spikesort.cli demo
python examples/test_my_recording.py --path synthetic --format synthetic --inspect-only

Write-Host "`nSETUP DONE. Next steps:" -ForegroundColor Green
Write-Host "  Desktop:     .\.venv\Scripts\python.exe -m spikesort.desktop"
Write-Host "  Web UI:      .\.venv\Scripts\Activate.ps1; `$env:PYTHONPATH='src'; uvicorn spikesort.api:app --port 8000   (open http://localhost:8000)"
Write-Host "  MCP (stdio): .\.venv\Scripts\python.exe -m spikesort.mcp_server"
Write-Host "  MCP (http):  .\.venv\Scripts\python.exe -m spikesort.mcp_server --transport streamable-http --port 8001"
Write-Host "  Test a Plexon file (inspect first!):"
Write-Host "    python examples/test_my_recording.py --path 'D:\data\session.pl2' --format auto --inspect-only"
Write-Host "    python examples/test_my_recording.py --path 'D:\data\session.pl2' --format auto --sorter tridesclous2 --max-seconds 300"
