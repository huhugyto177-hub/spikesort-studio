# SpikeSort Studio — User Guide

A friendly, step-by-step walkthrough: install it, sort your first session, curate it, export it, and then hand the boring parts to your AI agent.

**Who this is for:** electrophysiologists and their labmates — tetrodes, Neuropixels, MEAs, Utah arrays — whether you currently curate in Offline Sorter, Phy, or a pile of scripts.

---

## 1. Install

You need **Python 3.10+** and **Git**. Nothing else — the installer builds an isolated environment.

**Windows (PowerShell):**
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
✅ **You're done when** the script finishes with the synthetic smoke test — a demo session, sorted, with a unit table printed. That proves the whole pipeline works on your machine.

> Already have a Python environment you like? `pip install -e ".[full]"` from the repo root works too. Kilosort4 users: `pip install kilosort` and make sure your GPU drivers are current.

## 2. The desktop app and your agent

| Interface | Launch | Best for |
|---|---|---|
| **Desktop reviewer** | `python -m spikesort.desktop` | Label units, train the identifier, export |
| **Agent on that window** | already at `http://127.0.0.1:8765` | The agent reuses the file you opened |
| **MCP server** | `python -m spikesort.mcp_server` | An agent in its own process |

Open the desktop app first when you want the agent to work on a file that is already loaded.

## 3. Your first sort (synthetic, 2 minutes)

```bash
python examples/make_synthetic_demo.py
python -m spikesort.cli demo
```
You'll get a JSON unit table: spike counts, firing rates, ISI violations, SNR. Open the desktop app and load the same demo to click around: select units, look at waveforms and PCA, try labeling one as noise and combining two.

## 4. Your first real recording

### Step 1 — Inspect (always, no exceptions)
```bash
python examples/test_my_recording.py --path "D:\data\session.pl2" --format auto --inspect-only
```
Read three things in the output:
1. **Streams** — is there a continuous wideband/high-pass stream? Raw sorters need it. LFP-only or snippets-only files can't be raw-sorted (yet).
2. **Channels + sampling rate** — sane numbers for your rig?
3. **Duration** — plan your slice accordingly.

### Step 2 — Sort a 5-minute slice
```bash
python examples/test_my_recording.py --path "D:\data\session.pl2" --format auto --sorter tridesclous2 --max-seconds 300
```
Check: unit count in a plausible range? QC table sensible (real spike counts, low ISI violations on the good units)? If yes, the pipeline is proven on *your* data.

### Step 3 — Full session
Drop `--max-seconds` and let it run. CPU sorters on hours of tetrode data take a while — that's normal; run it in its own terminal.

### Choosing a sorter
| Your probe | Start with | Why |
|---|---|---|
| Tetrodes | `tridesclous2` or `mountainsort5` | CPU, no GPU, great on sparse channels |
| Neuropixels / dense silicon | `kilosort4` | Built for dense geometry; needs a GPU |
| HD-MEA | `spykingcircus2` or `kilosort4` | Handles very high channel counts |
| Not sure | `mountainsort5` | Forgiving default |

## 5. Curating in the desktop reviewer

1. **Open** your session (the app remembers the last one — agents can reopen it via the API).
2. **Scan the QC table.** Sort by ISI violations and spike count. The auto-labeler has already proposed good / MUA / noise *with reasons* — treat them as a first pass, not gospel.
3. **Inspect before you judge.** Click a unit: waveform shape, PCA cluster, ACG (a clean refractory dip?), ISI histogram, and its PETH around your task events.
4. **Label** — good / MUA / noise. Your labels are *teacher labels*: they outrank the model, and they're saved for training the identifier.
5. **Combine** units that are obviously one neuron split in two (same channel, complementary waveforms, cross-refractory in the CCG sense). Select ≥2 same-channel units and combine.
6. **Watch the streams.** Toggle LFP / wideband / high-pass under the raster to sanity-check artifacts and drift.

## 6. Train the identifier yourself

The identifier learns your judgments. It starts from the labels you enter.

1. Mark units **Good**, **Mua**, or **Noise**. Those labels are the teacher set.
2. Check **Train on this channel** only for channels you want in the model. The box clears when you switch channel.
3. Type a name and press **Save**. You can keep more than one identifier.
4. Press **Train identifier**. The weights are an Elman RNN stored under `annotations/identifiers/` on this machine.
5. On a later session, press **Apply identifier**. Each row shows the label and a probability. A label you saved by hand stays, and the probability is shown beside it.

## 7. Export

From the desktop app, the CLI, or your agent:
```bash
spikesort export SORTING_ID csv            # spike times
spikesort export SORTING_ID phy            # continue in Phy
spikesort export SORTING_ID mat            # MATLAB
```
Options that matter: include **noise** or not · include **waveforms / PCA** · include **LFP** · limit to a **time range** you selected. Default filename: `<recording>_sorted`.

## 8. Let your agent do it

1. Copy the config for your agent from `configs/` (Claude Desktop, Codex, Cursor, Muse, Grok…).
2. Start the MCP server — or simply leave the desktop app open; agents can use its built-in API at `http://127.0.0.1:8765` and reuse your loaded file.
3. Prompt in plain language (more in [examples/agent_prompts.md](../examples/agent_prompts.md)):

> "Open session.pl2, list the streams, sort with tridesclous2, and give me the units with ISI violations above 2%. Don't label or export anything until I say so."

**Ground rules the app enforces for agents:** originals never mutated · destructive actions can be previewed with `dry_run` · everything is written to the audit log · your teacher labels override the model.

## 9. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Inspect shows no wideband stream | File is snippets/LFP only — raw sorters can't run; check your acquisition export settings |
| `.pl2` won't open on first try | Known Neo quirk — retry once; keep the file on a local disk (not a network share) while opening |
| 0 units after sorting | Check the slice actually contains spikes; try `--max-seconds` on a busier segment; confirm bandpass didn't kill a low-rate session |
| Kilosort4 errors immediately | GPU/driver issue — fall back to `mountainsort5` (CPU) to keep working |
| Agent says "unknown recording_id" | IDs come from tool results — have the agent call `list_recordings` / `open_session` first; never let it invent IDs |
| Sorting is slow | Expected for CPU sorters on long sessions — validate on a slice, then run the full sort unattended |

## 10. Good habits

- **Inspect → slice → full.** Every new dataset, every time.
- **Keep the audit log** with your exported units — it's your methods section's best friend.
- **Label generously early.** Your teacher labels train the identifier and make every later session faster.
- **One session, one folder.** Exports default next to the recording name; keep it that way.

Questions, bugs, feature requests → GitHub issues. Real-data inspect outputs are the most helpful thing you can attach.
