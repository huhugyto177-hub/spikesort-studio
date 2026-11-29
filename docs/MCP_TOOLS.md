# MCP Tools — SpikeSort Studio

Server name: `spikesort-studio` · Transports: stdio (default), streamable-http (`--port 8001`, endpoint `/mcp`)

While the desktop app is open, prefer `http://127.0.0.1:8765` (`GET /capabilities`). That API shares the process that already holds the file. `POST /open` with the path in `annotations/session.json` reuses it. A separate MCP process must call `open_session`.

Continuous data: `list_continuous`, then `read_continuous(recording_id, stream, channel, t_start, t_stop)`. Streams cover LFP, wideband, and high-pass. `format=auto` opens Plexon, SpikeGLX, Open Ephys, Blackrock, Intan, NWB, Neuralynx, Tucker-Davis, Axon, Spike2, EDF, NeuroExplorer, Alpha Omega, MCS, MEArec, MaxWell, Biocam, NIX, MDA, SpikeGadgets, and Zarr.

All tools return JSON strings. IDs are short strings returned by earlier calls — agents must not invent IDs.

| Tool | Inputs | Returns | Notes |
|---|---|---|---|
| `list_recordings` | — | [{id, path, format, channels, duration_s}] | |
| `load_recording` | path, format="auto" | recording metadata + probe | Formats: spikeglx, nwb, openephys, blackrock, intan, plexon, binary, synthetic |
| `inspect_recording` | recording_id | fs, channels, bad-channel candidates, trace stats | |
| `preprocess_recording` | recording_id, freq_min=300, freq_max=6000, reference, remove_bad_channels | new recording_id (preprocessed) | Original never mutated |
| `list_sorters` | — | installed sorters + GPU/CPU + params | Mirrors `spikeinterface.sorters.installed_sorters()` |
| `run_sorting` | recording_id, sorter="mountainsort5", params={} | job_id / sorting_id | Async for long sorters; poll summary |
| `get_sorting_summary` | sorting_id | n_units, n_spikes, duration, sorter, status | |
| `compute_quality_metrics` | sorting_id | per-unit SNR, ISI viol., presence, amp cutoff, firing rate | SortingAnalyzer metrics |
| `list_units` | sorting_id, min_snr?, max_isi_violation?, label? | unit table filtered | The agent's main QC filter tool |
| `get_unit_detail` | sorting_id, unit_id | waveform template, ISI hist, ACG, spike times sample | Waveform as arrays (downsampled) |
| `merge_units` | sorting_id, unit_ids, dry_run=false | new sorting_id, preview if dry_run | Logged, undoable |
| `split_unit` | sorting_id, unit_id, method="pca_kmeans", n_clusters=2 | new sorting_id | v0.1: PCA+k-means on waveforms |
| `label_units` | sorting_id, unit_ids, label, dry_run=false | updated labels | label ∈ good, mua, noise, artifact, unsure |
| `export_sorting` | sorting_id, format, output_path? | exported path | format ∈ phy, nwb, csv, npy, mat |

## Prompts
- `sort_session_end_to_end` — guided pipeline: load → preprocess → sort → QC → report bad units
- `curate_with_qc_rules` — apply SNR/ISI/presence rules, dry-run first, then confirm

## Client configs
See `configs/` — claude_desktop_config.json, mcp.json (Codex/Cursor/generic), http example for Muse.
An agent needs NO custom code: point it at the server, it discovers tools via `tools/list`.
