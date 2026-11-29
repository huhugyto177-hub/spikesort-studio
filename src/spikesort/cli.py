"""Command line for people and for agents. Every command prints JSON except demo."""
import json
import sys
from pathlib import Path

from . import core

CAPABILITIES = {
    "app": "spikesort-studio",
    "desktop": "python -m spikesort.desktop",
    "agent_api": "http://127.0.0.1:8765 while the desktop app is open. GET /capabilities lists routes. POST /open reuses a file that process already loaded.",
    "commands": {
        "demo": "Build a synthetic session and print unit metrics.",
        "sorters": "List installed spike sorters.",
        "formats": "List acquisition systems and suffixes.",
        "capabilities": "This document.",
        "session": "Last file opened (annotations/session.json), including units and continuous streams.",
        "desktop": "Open the desktop reviewer.",
        "export": "spikesort export SORTING_ID FORMAT [PATH] — csv, units, json, npy, npz, mat, xlsx, phy. Default name is <recording>_sorted.",
    },
    "mcp": "python -m spikesort.mcp_server",
    "formats": "auto detects plexon, plexon2, spikeglx, openephys, blackrock, intan, nwb, neuralynx, tdt, axon, spike2, edf, neuroexplorer, alphaomega, axona, mcsraw, hdf5 (mearec, mcsh5, maxwell), biocam, nix, mda, spikegadgets, zarr.",
    "continuous": "list_continuous then read_continuous(recording_id, stream, channel, t_start, t_stop). Streams include LFP, wideband, and high-pass.",
    "identifier": {
        "kind": "elman-rnn",
        "weights": "annotations/identifier_rnn.npz",
        "card": "annotations/identifier_rnn.json",
        "train": "desktop Train identifier, or MCP train_identifier",
    },
    "export_formats": ["csv", "units", "json", "npy", "npz", "mat", "xlsx", "phy"],
    "notes": [
        "The desktop process and an MCP server do not share memory. Prefer the desktop agent API at http://127.0.0.1:8765 so the open file is reused.",
        "POST /open with the path in annotations/session.json returns the loaded session instead of parsing the file again.",
        "Teacher labels always win over the RNN.",
        "PCA points are [pc1, pc2, pc3].",
        "PETH is unit_peth(sorting_id, unit_id, event_index) after list_events. It counts every spike of the unit.",
        "Export omits noise and waveforms unless requested. t_start and t_end select a time range; omit both for the whole recording.",
    ],
}


def _print(obj):
    print(json.dumps(obj, indent=2))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "capabilities"
    if cmd in ("help", "capabilities", "--help", "-h"):
        _print(CAPABILITIES)
    elif cmd == "demo":
        rec, sort = core.make_synthetic()
        _print({
            "recording_id": rec.id,
            "sorting_id": sort.id,
            "n_units": len(sort.unit_ids),
            "units": core.list_units(sort.id),
        })
    elif cmd == "sorters":
        _print(core.list_sorters())
    elif cmd == "formats":
        _print(core.list_formats())
    elif cmd == "session":
        path = Path(__file__).resolve().parents[2] / "annotations" / "session.json"
        if not path.exists():
            _print({"error": "No desktop session yet. Open a file in the desktop app."})
        else:
            print(path.read_text(encoding="utf-8"))
    elif cmd == "desktop":
        from .desktop import main as launch
        launch()
    elif cmd == "export":
        if len(sys.argv) < 4:
            _print({"error": "usage: spikesort export SORTING_ID FORMAT [PATH]"})
            return
        sorting_id, fmt = sys.argv[2], sys.argv[3]
        output = sys.argv[4] if len(sys.argv) > 4 else None
        _print(core.export_sorting(sorting_id, fmt, output))
    else:
        _print({"error": f"unknown command {cmd}", "try": "spikesort capabilities"})


if __name__ == "__main__":
    main()
