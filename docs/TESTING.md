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
`blackrock` (.ns5/.nev) · `intan` (.rhd/.rhs) · `plexon` (.plx) · `plexon2` (.pl2)
For SpikeGLX, `--path` is the *folder* containing the .ap.bin, not the file itself in most setups.

## Plexon (.plx / .pl2) + tetrodes — read this first

.plx and .pl2 are **different formats with different readers** — the app auto-detects by suffix
(`--format auto` works), but never pass a .pl2 as `plexon`.

1. **Continuous data is the make-or-break question.** Spike sorting from raw needs the *continuous*
   wideband / SPKC channels in the file. Many Plexon files contain only thresholded spike *snippets*
   (waveforms cut at acquisition) + LFP — that's what Offline Sorter re-clusters, but a raw sorter
   (MountainSort5 etc.) has no continuous trace to detect spikes from. In OFS terms: if your file has
   continuous channels (WB/SPKC) you're fine; if it's snippets-only, tell us — snippet re-clustering
   is a separate mode on the roadmap, not the raw pipeline.
   The `--inspect-only` run tells us: check the channel count / stream it reports.
2. **.pl2 caveat:** the PL2 reader (Neo Plexon2IO) needs Plexon's DLL (Neo tries to download it) and
   is only partially lazy / occasionally needs retries opening. Windows is the smoothest path for .pl2.
   .plx (versions 100–106) is pure-Python and the easier first test if you have both.
3. **Sorter choice for tetrodes:** use `tridesclous2` (built for tetrodes/few channels) or
   `mountainsort5`. Do **not** use Kilosort4 for tetrodes — it's designed for dense probes.
4. **Known v0.1 limitation:** tetrode grouping / probe geometry isn't set yet, so channels are sorted
   together rather than per-tetrode. Fine for a first load/QC test; per-tetrode sorting is a v0.2 item.

```bash
# Plexon first test — inspect only
python examples/test_my_recording.py --path session.plx --format auto --inspect-only
python examples/test_my_recording.py --path session.pl2 --format auto --inspect-only
# Then sort (tetrode-appropriate sorter)
python examples/test_my_recording.py --path session.plx --format auto --sorter tridesclous2
```

## Huge files (multi-GB / hours long) — the right test sequence

Real sorting runs **locally, on the machine where the data lives** — not on Vercel, not in a chat upload.
Vercel only hosts the static demo page; it cannot read your drive, has no GPU, and its functions time out
long before a real sorter finishes. That's by design, same as Offline Sorter being a desktop app.

For a huge session, never start with the full file:
```bash
# 1. Inspect only — lazy header read, does NOT load the whole file into RAM
python examples/test_my_recording.py --path session.pl2 --format auto --inspect-only
# 2. Sort just the first 5 minutes
python examples/test_my_recording.py --path session.pl2 --format auto --sorter tridesclous2 --max-seconds 300
# 3. Only when 5 min looks right: full session (expect sorting output to need several GB of free disk,
#    and CPU sorting of hours of tetrode data to take a while — let it run)
python examples/test_my_recording.py --path session.pl2 --format auto --sorter tridesclous2
```
Point `--path` at the file in place — do not copy a huge file into the repo folder.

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
