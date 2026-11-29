# Design — SpikeSort Studio

The current application is the desktop reviewer described in the [README](../README.md). This note keeps the earlier design for the sorting engine, the quality metrics, and the agent tools.



## 1. What Offline Sorter does well (to keep)
From Plexon OFS v4 (verified 2026-11-27):
- 2D/3D feature space (PCA, peak, valley, energy, FWHM + 20 features), manual + auto + template sorting
- Timeline view: continuous + spikes together, raster
- Spike extraction from continuous: voltage / energy / nonlinear-energy threshold, low-cut filter
- Quality metrics: SNR, isolation distance, L-ratio; sort-quality vs parameter scan graphs; SCAN files
- Time segments: named/colored, clusters-vs-time, quality-vs-time, templates-vs-time (drift)
- Overlapping waveform analysis, digital referencing, high-cut on continuous, MAD/std tolerances
- Export: NeuroExplorer, MATLAB, Excel/text, sort summary to PowerPoint
- Batch mode commands

## 2. What OFS cannot do (our wedge)
- Neuropixels / HD-MEA / high-channel probes (OFS is single-electrode / stereotrode / tetrode era)
- Modern sorters: Kilosort4, MountainSort5, SpykingCircus2, DARTsort
- Cross-platform, open, scriptable — no Python API, no headless/batch on Linux/Mac, no cloud GPU
- **No agent interface at all.** An LLM cannot load, sort, QC, or curate in OFS.

## 3. Architecture decisions
- **Core in Python, SpikeInterface as the abstraction.** One API for 30+ formats and ~20 sorters.
  Do NOT write a sorter from scratch in v1 — wrap the ecosystem, own the UX + MCP layer.
- **State = a project folder** (`project.json` + `recordings/`, `sortings/<id>/`, `audit_log.jsonl`).
  Portable, git-friendly (LFS for data), inspectable by an agent without the UI running.
- **MCP first, REST second.** MCP tools call `core.py` directly. FastAPI also calls `core.py`.
  No logic duplicated in the MCP layer — agents and humans see identical results.
- **Two MCP transports, both shipped:** stdio for local clients (Claude Desktop, Codex)
  and streamable-http for hosted / Muse / remote agents. Same tools either way.
- **Graceful degradation:** if SpikeInterface / a sorter isn't installed, core falls back to a
  synthetic numpy backend so the UI + MCP can be demoed and tested anywhere (incl. this VM, no GPU).
- **Jobs are async:** sorting can take minutes-hours. `run_sorting` returns a job_id;
  `get_sorting_summary` polls. The desktop app shows progress; an agent gets the same through the local API.

## 4. Data flow — agent end-to-end
```
Agent: load_recording(path="session1/", format="spikeglx")
  -> core loads extractor, caches metadata (channels, fs, duration, probe)
Agent: preprocess_recording(recording_id, bandpass=[300,6000], reference="global", remove_bad_channels=true)
Agent: run_sorting(recording_id, sorter="kilosort4")  -> job_id
Agent: compute_quality_metrics(sorting_id)            -> per-unit QC table
Agent: list_units(sorting_id, min_snr=5, max_isi_violation=0.02)
Agent: merge_units(...) / label_units(..., dry_run=true -> confirm)
Human: opens the desktop reviewer, sees that sorting, and trains the identifier from those labels
Agent/Human: export_sorting(sorting_id, format="phy" | "nwb" | "csv")
```

## 5. UI layout (OFS-familiar, modern web)
```
┌──────────┬────────────────────────────────┬──────────────┐
│ Channels │  Timeline (trace + raster)     │ Units list   │
│ Recordings│ Waveforms (overlay + template)│ QC table     │
│ Sortings ├────────────────────────────────┤ Labels       │
│ Jobs     │  Feature space (PCA scatter)   │ ISI / ACG    │
│ Audit log│  [lasso] [box] [template]      │ Metrics      │
└──────────┴────────────────────────────────┴──────────────┘
```
Canvas for waveforms/scatter (10k+ spikes), not SVG. Plot data served as downsampled JSON / binary.

## 6. Business / distribution (reuse your playbook)
- Same pattern as Data Figure Studio: free web demo (synthetic + small uploads), MCP Registry listing,
  llms.txt + openapi, per-call / credit pricing only for hosted GPU sorting — local use stays free/open.
- Target users: ephys labs (Neuropixels first), BCI/neurotech companies, core facilities doing batch sorting.
