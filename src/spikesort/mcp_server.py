"""
MCP server — lets ANY agent (Claude, Codex, Grok, Muse, Cursor) do spike sorting.
Run:
  python -m spikesort.mcp_server                                   # stdio
  python -m spikesort.mcp_server --transport streamable-http --port 8001  # http -> /mcp
"""
from __future__ import annotations
import argparse, json
try:
    from mcp.server.fastmcp import FastMCP  # mcp < 2
    mcp = FastMCP("spikesort-studio")
except ModuleNotFoundError:
    from mcp.server.mcpserver import MCPServer  # mcp >= 2, FastMCP renamed
    mcp = MCPServer("spikesort-studio")
from . import core

@mcp.tool()
def list_recordings() -> str:
    """List all recordings loaded in this SpikeSort project."""
    return json.dumps([core.asdict(r) for r in core.RECORDINGS.values()], indent=2)

@mcp.tool()
def load_recording(path: str, format: str = "auto") -> str:
    """Load one recording. format=auto detects Plexon, SpikeGLX, Open Ephys, Blackrock, Intan, NWB, Neuralynx, Tucker-Davis, Axon, Spike2, EDF, NeuroExplorer, Alpha Omega, Axona, MCS, MEArec, MaxWell, Biocam, NIX, MDA, SpikeGadgets, and Zarr. Use path='synthetic' for a demo. Prefer open_session, which also imports stored spikes and writes annotations/session.json."""
    return json.dumps(core.load_recording(path, format), indent=2)

@mcp.tool()
def list_formats() -> str:
    """List acquisition systems and file suffixes this build can open."""
    return json.dumps(core.list_formats(), indent=2)

@mcp.tool()
def open_session(path: str, format: str = "auto") -> str:
    """Open a file the way the desktop app does: load, import stored spikes, label units, and write annotations/session.json. If this process already has the file, the loaded session is reused."""
    return json.dumps(core.open_session(path, format), indent=2)

@mcp.tool()
def inspect_recording(recording_id: str) -> str:
    """Inspect a recording: sampling rate, duration, continuous streams (LFP, wideband), and whether raw sorting applies."""
    try:
        return json.dumps(core.describe_recording(recording_id), indent=2)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

@mcp.tool()
def preprocess_recording(recording_id: str, freq_min: float = 300.0, freq_max: float = 6000.0, reference: str = "global", remove_bad_channels: bool = True) -> str:
    """Preprocess: bandpass filter + common reference + bad-channel removal. Returns a NEW recording_id."""
    return json.dumps(core.preprocess_recording(recording_id, freq_min, freq_max, reference, remove_bad_channels), indent=2)

@mcp.tool()
def list_sorters() -> str:
    """List spike sorters installed on this machine (Kilosort4, MountainSort5, etc.)."""
    return json.dumps(core.list_sorters(), indent=2)

@mcp.tool()
def run_sorting(recording_id: str, sorter: str = "mountainsort5") -> str:
    """Run spike sorting on a recording. Default mountainsort5 (CPU). Use kilosort4 for Neuropixels with GPU."""
    return json.dumps(core.run_sorting(recording_id, sorter), indent=2)

@mcp.tool()
def get_sorting_summary(sorting_id: str) -> str:
    """Get summary of a sorting: number of units, spikes, sorter, labels."""
    s = core.SORTINGS.get(sorting_id)
    if not s: return json.dumps({"error": f"unknown sorting_id {sorting_id}"})
    return json.dumps({"sorting_id": s.id, "recording_id": s.recording_id, "sorter": s.sorter,
                       "n_units": len(s.unit_ids), "unit_ids": s.unit_ids, "labels": s.labels, "status": s.status}, indent=2)

@mcp.tool()
def compute_quality_metrics(sorting_id: str) -> str:
    """Compute per-unit quality metrics: SNR, ISI violations, presence ratio, amplitude cutoff, firing rate."""
    return json.dumps(core.compute_quality_metrics(sorting_id), indent=2)

@mcp.tool()
def list_units(sorting_id: str, min_snr: float | None = None, max_isi_violation: float | None = None, label: str | None = None) -> str:
    """List units, optionally filtered by QC. E.g. min_snr=5, max_isi_violation=0.02 to find clean single units."""
    return json.dumps(core.list_units(sorting_id, min_snr, max_isi_violation, label), indent=2)

@mcp.tool()
def get_unit_detail(sorting_id: str, unit_id: str) -> str:
    """Get one unit's detail: spike count, first spike times, label, metrics."""
    metrics = [m for m in core.compute_quality_metrics(sorting_id) if m["unit_id"] == str(unit_id)]
    s = core.SORTINGS.get(sorting_id)
    times = (s.spike_trains.get(str(unit_id), [])[:20] if s else [])
    return json.dumps({"unit_id": unit_id, "metrics": metrics, "first_spike_times_s": times}, indent=2)

@mcp.tool()
def merge_units(sorting_id: str, unit_ids: list[str], dry_run: bool = False) -> str:
    """Merge units into one. Set dry_run=true to preview without changing anything."""
    return json.dumps(core.merge_units(sorting_id, [str(u) for u in unit_ids], dry_run), indent=2)

@mcp.tool()
def split_unit(sorting_id: str, unit_id: str, n_clusters: int = 2) -> str:
    """Split a unit into n_clusters (v0.1 stub — PCA k-means lands in v0.2, returns guidance)."""
    return json.dumps({"sorting_id": sorting_id, "unit_id": unit_id, "note": "split via PCA+k-means on waveforms — v0.2", "requested_clusters": n_clusters})

@mcp.tool()
def label_units(sorting_id: str, unit_ids: list[str], label: str, dry_run: bool = False) -> str:
    """Label units: good | mua | noise | artifact | unsure. dry_run=true previews."""
    return json.dumps(core.label_units(sorting_id, [str(u) for u in unit_ids], label, dry_run), indent=2)

@mcp.tool()
def export_sorting(sorting_id: str, format: str = "csv", output_path: str | None = None, include_noise: bool = False, include_waveforms: bool = False, include_pca: bool = False, t_start: float | None = None, t_end: float | None = None, include_lfp: bool = False) -> str:
    """Export spike times. format: csv|units|json|npy|npz|mat|xlsx|phy. Default file name is <recording>_sorted. Omit t_start and t_end to export the whole recording. Noise, waveforms, PCA, and LFP stay out unless requested."""
    return json.dumps(core.export_sorting(sorting_id, format, output_path, include_noise, include_waveforms, include_pca, t_start, t_end, include_lfp), indent=2)

@mcp.tool()
def list_continuous(recording_id: str) -> str:
    """List continuous streams (LFP, wideband, high-pass) with channel names, sampling rate, and duration."""
    return json.dumps(core.list_continuous(recording_id), indent=2)

@mcp.tool()
def read_continuous(recording_id: str, stream: str = "0", channel: str = "0", t_start: float = 0.0, t_stop: float | None = None, max_points: int = 2000) -> str:
    """Read one continuous channel. stream and channel are an index or a name. t_stop defaults to 2 seconds after t_start. max_points downsamples the arrays."""
    return json.dumps(core.read_continuous(recording_id, stream, channel, t_start, t_stop, max_points), indent=2)

@mcp.tool()
def combine_units(sorting_id: str, unit_ids: list[str]) -> str:
    """Combine units on the same channel into one unit, keeping this sorting id."""
    return json.dumps(core.combine_units(sorting_id, [str(u) for u in unit_ids]), indent=2)

@mcp.tool()
def list_events(recording_id: str) -> str:
    """List TTL / digital event channels in a recording, with event counts."""
    return json.dumps(core.list_events(recording_id), indent=2)

@mcp.tool()
def unit_peth(sorting_id: str, unit_id: str, event_index: int, pre_s: float = 1.0, post_s: float = 2.0, bin_s: float = 0.05) -> str:
    """Peri-event time histogram: one unit's rate aligned to a TTL channel. event_index comes from list_events."""
    return json.dumps(core.unit_peth(sorting_id, unit_id, event_index, pre_s, post_s, bin_s), indent=2)

@mcp.tool()
def channel_pca(sorting_id: str, channel: str, per_unit: int = 180) -> str:
    """3-component PCA of snippets on one channel. Each unit's points are [pc1, pc2, pc3]."""
    return json.dumps(core.channel_pca(sorting_id, channel, per_unit), indent=2)

@mcp.tool()
def train_identifier(sorting_id: str) -> str:
    """Train the Elman RNN on annotations/teacher.json and save every weight to annotations/identifier_rnn.npz."""
    from . import identifier
    return json.dumps(identifier.train_identifier(sorting_id), indent=2)

@mcp.tool()
def apply_identifier(sorting_id: str) -> str:
    """Label units with the saved RNN. Labels already in teacher.json are kept."""
    from . import identifier
    return json.dumps(identifier.apply_identifier(sorting_id), indent=2)

@mcp.prompt()
def sort_session_end_to_end() -> str:
    return ("Load my recording, preprocess it (bandpass 300-6000 Hz, common median reference, remove bad channels), "
            "check which sorters are installed, run the best available one (kilosort4 for Neuropixels/GPU, otherwise mountainsort5), "
            "compute quality metrics, and report: how many units, how many pass SNR>=5 and ISI violation <=0.02, and which units look like noise.")

@mcp.prompt()
def curate_with_qc_rules() -> str:
    return ("Compute quality metrics for this sorting. Dry-run label as noise any unit with ISI violation > 0.05 or SNR < 3. "
            "Show me the dry-run first. After I confirm, apply the labels, then list the remaining good units.")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--transport", default="stdio", choices=["stdio", "streamable-http", "sse"])
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    try:
        if args.transport != "stdio":
            mcp.settings.port = args.port; mcp.settings.host = args.host
        mcp.run(transport=args.transport)
    except Exception:
        # mcp 2.x run signature differs — fall back to default run with transport only
        mcp.run(transport=args.transport) if args.transport == "stdio" else mcp.run(transport=args.transport, host=args.host, port=args.port)

if __name__ == "__main__":
    main()
