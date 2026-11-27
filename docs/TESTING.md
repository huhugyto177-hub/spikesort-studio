# Testing SpikeSort Studio on your own recording

> Honest status: v0.1 — the synthetic pipeline is verified end-to-end (2/2 tests, 14 MCP tools).
> Real-file loading is wired through SpikeInterface, but YOUR test is the first real-data E2E.
> If a format/sorter fails, that's exactly what we want to find — report the error and it becomes the v0.2 fix list.

## Which way to test?

| Your situation | Best way |
|---|---|
| Small file (< ~200 MB, e.g. a tetrode .plx/.nex, a short NWB) | Send it here in chat — Muse runs it in this workspace and reports back |
| Normal session (GBs — Neuropixels, SpikeGLX, OpenEphys) | Run it on YOUR computer (below) — data never leaves your machine |
| You want to test the *agent* experience | Install locally, connect Claude/Codex/Muse via MCP (bottom) |

## A. Run on your computer (recommended for real sessions)

```bash
git clone https://github.com/huhugyto177-hub/spikesort-studio.git
cd spikesort-studio
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[full]"     # SpikeInterface + MountainSort5 + web UI
# Kilosort4 (GPU/Neuropixels) also: pip install kilosort

# Step 1 — just check your file loads (do this first!)
python examples/test_my_recording.py --path /path/to/your/data --format spikeglx --inspect-only

# Step 2 — full test: preprocess + sort (CPU sorter, safest first run) + QC + CSV export
python examples/test_my_recording.py --path /path/to/your/data --format spikeglx --sorter mountainsort5
```

Format flag: `spikeglx` (folder with .ap.bin/.meta) · `nwb` (.nwb file) · `openephys` (folder) ·
`blackrock` (.ns5/.nev) · `intan` (.rhd/.rhs) · `plexon` (.plx/.pl2)
For SpikeGLX, `--path` is the *folder* containing the .ap.bin, not the file itself in most setups.

**GPU note:** Kilosort4 needs an NVIDIA GPU + CUDA. No GPU? MountainSort5 / Tridesclous2 are CPU and are the right first test anyway.

## B. Send a small file here

Tell Muse: the format/system it came from (Plexon? Neuropixels? tetrode?), and attach the file.
Muse will run inspect -> preprocess -> sort -> QC here and show you the unit table.
Don't send a multi-GB session this way — use option A for those.

## C. Test with your own AI agent (the MCP point of the app)

```bash
# Terminal 1 — start the MCP server (HTTP, for Muse / remote agents)
python -m spikesort.mcp_server --transport streamable-http --port 8001   # http://127.0.0.1:8001/mcp
# — or stdio for Claude Desktop / Codex: copy configs/claude_desktop_config.json or configs/mcp.json into your client
```
Then prompt your agent:
> Use SpikeSort: load my recording at <path> (format spikeglx), inspect it first and tell me channels/duration/bad channels. Then preprocess, list which sorters are installed, run mountainsort5, compute quality metrics, and list units passing SNR>=5 and ISI violation <=0.02.

## What a good first test checks
1. Loads? Correct channel count / sampling rate / duration?
2. Bad-channel detection sensible?
3. Sorter finishes? Unit count plausible vs your Offline Sorter / Kilosort result on the same session?
4. QC table: do the units you'd call good in OFS pass SNR/ISI here?
5. CSV export opens and spike times match?

Compare against your known-good OFS/Kilosort sorting of the SAME session — that's the real benchmark.
