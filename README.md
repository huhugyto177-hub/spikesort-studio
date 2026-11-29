# SpikeSort Studio

### Offline Sorter, rebuilt for humans **and** AI agents

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![Built on SpikeInterface](https://img.shields.io/badge/Built%20on-SpikeInterface-orange.svg)](https://spikeinterface.readthedocs.io/)
[![MCP server](https://img.shields.io/badge/Agent%20interface-MCP-purple.svg)](docs/MCP_TOOLS.md)

**SpikeSort Studio is a desktop spike-sorting reviewer that you and your AI agent use together.** You label units in the app. Those labels train an identifier that belongs to you. Claude, Codex, Grok, Muse, or Cursor can then open the same session, apply that identifier, and export — while every label you saved by hand stays in charge.

> *"Load today's PL2, run the sorter, flag the bad units, combine the split ones, and export the good units with LFP."*
> — that's not a roadmap item. That's a prompt you can give your agent today.

![Architecture](docs/assets/architecture.svg)

---

## Table of contents
- [Why SpikeSort Studio?](#why-spikesort-studio)
- [What you get](#what-you-get)
- [Quick start (5 minutes, no data needed)](#quick-start-5-minutes-no-data-needed)
- [Your first real recording](#your-first-real-recording)
- [Supported formats](#supported-formats)
- [Sorters](#sorters)
- [Connect your AI agent](#connect-your-ai-agent)
- [Train the identifier yourself](#train-the-identifier-yourself)
- [Quality control you can trust](#quality-control-you-can-trust)
- [Exports](#exports)
- [Working with huge files](#working-with-huge-files)
- [Guides](#guides)
- [Honest status & limitations](#honest-status--limitations)
- [Roadmap](#roadmap)
- [License](#license)

---

## Why SpikeSort Studio?

Offline Sorter is trusted by generations of electrophysiologists — but it is Windows-only, closed-source, predates Neuropixels and modern sorters, and has no API. Meanwhile the field moved:

- **Probes:** Neuropixels, HD-MEA, tetrodes, Utah arrays — often in the same lab
- **Sorters:** Kilosort4, MountainSort5, SpykingCircus2, Tridesclous2 — not one vendor's algorithm
- **Workflows:** nobody wants to click 200 times per session anymore

SpikeSort Studio keeps the Offline Sorter way of working — waveforms, PCA feature space, ISI/ACG, QC table, manual curation — and adds the two things the classic tool never had: **a modern open engine (SpikeInterface)** and **a first-class agent interface (MCP)**.

![Workflow](docs/assets/workflow.svg)

## What you get

### 🖥️ Desktop reviewer (the main app)
A native PySide6 app for hands-on curation. This is the built-in demo. The selected channel row is blue, and the active PCA tab — here **3D** — is blue as well.

![SpikeSort Studio desktop reviewer showing the channel sheet, 3D PCA, waveforms, PETH, ISI, the unit list, and LFP.](docs/images/reviewer.png)

The same screen, named:

![Layout of the desktop reviewer: channels on the left, PCA and waveforms above PETH and ISI, units above LFP.](docs/assets/desktop-layout.svg)

- **Channels** is a sheet: Good, MUA, Noise, unit count, and waveform count. The selected row is highlighted, and that electrode is what every other panel shows.
- **PCA** is 2D or 3D. The selected tab is highlighted. A good unit keeps one color on the plot and in the unit list. Noise is grey.
- **Waveforms** draws up to 200 snippets per unit. An export can include every snippet.
- **ISI** marks 2 ms with a dashed line. Scroll on the plot to widen the time axis.
- **PETH** uses every spike of the selected unit, aligned to the chosen TTL.
- **LFP** follows the electrode number, so SPK16 opens FP16. Wideband and high-pass streams are available when the file has them.
- Label with **Good**, **Mua**, or **Noise**. Shift+click several rows, then **Combine selected**.
- **Train on this channel** is how you teach the identifier. Check it on a channel you have labeled. Name the identifier and press **Save**. Labels you saved by hand stay in place, on this session and on the next one.
- Leave the window open. An agent uses `http://127.0.0.1:8765` and works on the file already loaded.

### 🤖 Your AI agent, on the same session
One MCP server, every agent — no vendor lock-in:

![Agent flow](docs/assets/agent-flow.svg)

| Agent client | How it connects |
|---|---|
| Claude Desktop / Claude Code | stdio — `configs/claude_desktop_config.json` |
| Muse | streamable-http — `http://127.0.0.1:8001/mcp` |
| Codex / Cursor / Windsurf | stdio or http — `configs/mcp.json` |
| Grok / your own agent | stdio or http — same configs |

Full tool reference, safety model, and copy-paste prompts: **[docs/MCP_TOOLS.md](docs/MCP_TOOLS.md)** and **[examples/agent_prompts.md](examples/agent_prompts.md)**.

### ⌨️ CLI for scripts
Every command prints JSON, so scripts and agents can chain them:
```bash
spikesort capabilities   # what this install can do
spikesort demo           # synthetic session + unit metrics
spikesort formats        # acquisition systems this install can open
spikesort sorters        # sorters installed on this machine
spikesort export SORTING_ID csv   # csv · units · json · npy · npz · mat · xlsx · phy
```

## Quick start (5 minutes, no data needed)

**Prerequisites:** Python 3.10+ and Git. Everything installs into a local virtual environment — your system Python and your data are untouched.

**Windows (PowerShell) — one command does everything:**
```powershell
git clone https://github.com/huhugyto177-hub/spikesort-studio.git
cd spikesort-studio
powershell -ExecutionPolicy Bypass -File setup_pc.ps1
```
**Mac / Linux:**
```bash
git clone https://github.com/huhugyto177-hub/spikesort-studio.git
cd spikesort-studio
bash setup_pc.sh
```
The setup script checks your Python, builds the environment, installs SpikeInterface and the app, and runs a synthetic smoke test so you know the install works *before* you point it at real data.

**Then open the reviewer, and point your agent at it:**
```bash
# Desktop reviewer — you label units and train the identifier here
python -m spikesort.desktop

# MCP server, if your agent connects over stdio or HTTP
python -m spikesort.mcp_server
python -m spikesort.mcp_server --transport streamable-http --port 8001
```

With the desktop window open, the agent can skip a second parse and call `http://127.0.0.1:8765`.

No recording handy? Generate the synthetic demo and sort it end-to-end:
```bash
python examples/make_synthetic_demo.py
python -m spikesort.cli demo
```

## Your first real recording

Worked example — a Plexon session (full guide: **[docs/TESTING.md](docs/TESTING.md)** and **[docs/USER_GUIDE.md](docs/USER_GUIDE.md)**):

```bash
# Step 1 — ALWAYS inspect first (fast, reads headers/streams only)
python examples/test_my_recording.py --path "D:\data\session.pl2" --format auto --inspect-only

# Step 2 — sort a 5-minute slice to validate the pipeline
python examples/test_my_recording.py --path "D:\data\session.pl2" --format auto --sorter tridesclous2 --max-seconds 300

# Step 3 — full session, once the slice looks right
python examples/test_my_recording.py --path "D:\data\session.pl2" --format auto --sorter tridesclous2
```

Sorter picking, in one line each: **tetrodes → Tridesclous2 or MountainSort5** (CPU, no GPU needed) · **Neuropixels / dense probes → Kilosort4** (GPU) · **when in doubt → MountainSort5**.

> ⚠️ One thing the inspect step tells you: whether your file holds **continuous wideband data** (what raw sorters need) or **only thresholded spike snippets** (common in older Plexon setups — Offline Sorter re-clusters those). If it's snippets-only, you'll see it in the stream list before you waste a sort.

## Supported formats

`format=auto` detects the system from the file. Continuous streams (LFP / wideband / high-pass), events, and already-sorted units are read where the format provides them.

| Family | Formats |
|---|---|
| **Plexon** | `.plx` (v100–106), `.pl2` |
| **Neuropixels / Imec** | SpikeGLX |
| **Open Ephys** | legacy + binary |
| **Blackrock** | `.nsx` / `.nev` |
| **Intan** | `.rhd` / `.rhs` |
| **Standard** | NWB, EDF, BrainVision |
| **Also** | Neuralynx, Tucker-Davis (TDT), Axon, Spike2, NeuroExplorer, Alpha Omega, MCS, MEArec, MaxWell, Biocam, NIX, MDA, SpikeGadgets, Zarr, raw binary |

## Sorters

Any sorter SpikeInterface finds installed on your machine: **Kilosort4** (GPU; Neuropixels default), Kilosort 2/3, **MountainSort5** (CPU), **SpykingCircus2**, **Tridesclous2**, HerdingSpikes, IronClust. Run `spikesort sorters` to see yours. Preprocessing built in: bandpass 300–6000 Hz, common median/average reference, whitening, bad-channel detection/removal.

## Connect your AI agent

The desktop app is the session. Open a recording there, then let the agent work on that same file.

1. Leave SpikeSort Studio open. The agent API is already at `http://127.0.0.1:8765`. `GET /capabilities` lists the routes. `POST /open` reuses a file this process has loaded.
2. Or start `python -m spikesort.mcp_server` and paste a config from `configs/` into Claude Desktop, Codex, Cursor, Muse, or Grok. A separate MCP process does not see the desktop's memory, so it calls `open_session` itself.
3. Give it a job. Starter prompts that work today:

> *"Use SpikeSort Studio: open my session, list the continuous streams, sort it with Tridesclous2, compute quality metrics, and show me every unit with ISI violations above 2%."*

> *"Label the units the auto-labeler called noise, but show me the list first — don't export anything yet."*

> *"Export the good units to CSV and Phy, including waveforms, PCA, and LFP, for the time range I selected."*

**Safety model:** agents act through logged tools, destructive operations support `dry_run` previews, originals are never mutated, and every action lands in an audit log. The identifier may suggest a label. A label you saved yourself replaces that suggestion. Details: [docs/MCP_TOOLS.md](docs/MCP_TOOLS.md).

## Train the identifier yourself

The identifier is an Elman RNN that learns the way *you* mark good units, MUA, and noise. It does not ship with a finished judgment of your data. You build it.

1. Label units in the desktop app. Those labels are the teacher set.
2. Check **Train on this channel** for each channel that should update the model. The box clears when you change channel, so you opt in one channel at a time.
3. Type a name and press **Save**. You can keep more than one identifier and switch among them.
4. Press **Train identifier** to fit the weights, then **Apply identifier** on a later session. Each unit shows the label and the model's probability.
5. A label you entered by hand is kept. The probability is still shown beside it, so you can see what the model would have said.

Weights and the model card stay on your machine, under `annotations/identifiers/`.

## Quality control you can trust

Spike sorting software should never invent numbers. In SpikeSort Studio:

- **Spike counts, firing rates, and ISI-violation fractions are computed from the actual spike trains** of your sorting.
- **SNR is shown only when it was genuinely measured** from waveforms (or provided by the sorter). Unmeasured = `n/a`, never a plausible-looking estimate.
- Auto-labels always come with **reasons**, and you can overrule every one of them.

## Exports

`csv` (spike times) · `units` · `json` · `npy` · `npz` · `mat` (MATLAB) · `xlsx` · `phy` (continue curation in Phy). Options: include/exclude noise units, waveforms, PCA, and **LFP**; restrict to a selected time range or export the whole recording.

## Working with huge files

Real ephys data is huge — the app is built for that reality:

- **Nothing is uploaded anywhere.** Sorting and identifier training run on your machine, next to your disks.
- **Inspect first** — headers and stream info, in seconds.
- **Slice to validate** — `--max-seconds 300` proves the pipeline on 5 minutes before you commit hours.
- **Agents reuse the open file** through the desktop API instead of re-parsing it in a second process.

## Guides

| Guide | What it's for |
|---|---|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Step-by-step: install → first sort → curation → export → agents |
| [docs/TESTING.md](docs/TESTING.md) | Testing on your own recordings, incl. the Plexon path |
| [docs/PC_DEPLOY.md](docs/PC_DEPLOY.md) | Installing on your own PC; how an agent can work there with you |
| [docs/MCP_TOOLS.md](docs/MCP_TOOLS.md) | Every MCP tool, the desktop Agent API, the safety model |
| [docs/DESIGN.md](docs/DESIGN.md) | Architecture and design decisions |
| [examples/agent_prompts.md](examples/agent_prompts.md) | Copy-paste prompts for your agent |

## Project layout

```
src/spikesort/core.py             # engine: formats, sorting, QC, export (no UI deps)
src/spikesort/desktop.py          # PySide6 desktop reviewer
src/spikesort/agent_api.py        # agent API inside the desktop process (127.0.0.1:8765)
src/spikesort/mcp_server.py       # MCP server — stdio + streamable-http
src/spikesort/identifier.py       # identifier you train from your own labels
src/spikesort/cli.py              # CLI (JSON out)
configs/                          # ready-to-paste MCP configs per agent client
examples/                         # synthetic demo, test-my-recording script, agent prompts
docs/                             # guides, design, figures (docs/assets)
```

## Honest status & limitations

This is **v0.1, under active development** — built by a working electrophysiologist, tested daily on real lab data, and improving in the open. Known limits, stated plainly:

- Real-file end-to-end verification is ongoing (Plexon PLX/PL2 + tetrodes first; SpikeGLX/NWB next).
- Full SortingAnalyzer-based quality metrics (isolation distance, L-ratio, waveform-template SNR for every unit) are on the v0.2 list; until then some secondary metrics are placeholders and are being replaced with measured values — the headline metrics above are real.
- Snippet-only files (no continuous stream) need the planned re-clustering mode; the inspect step tells you if that's your file.
- The product name is a working name. 🙂

Found a bug on your data? Open an issue with the inspect output — real-data reports drive the roadmap.

## Roadmap

- [x] **v0.1** — Desktop reviewer, agent API, MCP server, and an identifier you train yourself
- [ ] **v0.2** — Real-file E2E across formats, SortingAnalyzer QC, Phy export round-trip, tetrode grouping
- [ ] **v0.3** — Snippet re-clustering mode, sorter comparison (agreement matrix), parameter scan parity
- [ ] **v0.4** — Drift/motion views, batch across sessions, packaged desktop installer
- [ ] **v1.0** — MCP Registry listing, multi-session projects, cloud-GPU job queue (opt-in)

## License

MIT — see [LICENSE](LICENSE). Use it, fork it, ship it in your lab's pipeline.

---

*Built on [SpikeInterface](https://spikeinterface.readthedocs.io/). Inspired by Plexon Offline Sorter. Made for the era when your lab partner might be an AI agent.*
