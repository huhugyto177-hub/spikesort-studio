#!/usr/bin/env bash
# SpikeSort Studio — one-click setup on Mac / Linux
#   bash setup_pc.sh
set -e
REPO_URL="https://github.com/huhugyto177-hub/spikesort-studio.git"
command -v git >/dev/null || { echo "MISSING: git — install it first"; exit 1; }
command -v python3 >/dev/null || { echo "MISSING: python3 (3.10+) — install it first"; exit 1; }
python3 -c "import sys; assert sys.version_info >= (3,10), sys.version"

if [ -d spikesort-studio ]; then cd spikesort-studio && git pull; else git clone "$REPO_URL"; cd spikesort-studio; fi
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[full]"
# Optional, GPU only (Neuropixels/Kilosort4): pip install kilosort

echo "Running synthetic smoke test..."
PYTHONPATH=src python -m spikesort.cli demo
PYTHONPATH=src python examples/test_my_recording.py --path synthetic --format synthetic --inspect-only

echo ""
echo "SETUP DONE. Next steps:"
echo "  Web UI:      source .venv/bin/activate; PYTHONPATH=src uvicorn spikesort.api:app --port 8000   (http://localhost:8000)"
echo "  MCP (stdio): python -m spikesort.mcp_server"
echo "  MCP (http):  python -m spikesort.mcp_server --transport streamable-http --port 8001"
echo "  Test a Plexon file (inspect first!):"
echo "    python examples/test_my_recording.py --path /path/to/session.pl2 --format auto --inspect-only"
echo "    python examples/test_my_recording.py --path /path/to/session.pl2 --format auto --sorter tridesclous2 --max-seconds 300"
