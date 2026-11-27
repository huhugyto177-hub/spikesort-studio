"""
Test SpikeSort Studio on YOUR recording — one command.

Usage:
  python examples/test_my_recording.py --path /path/to/recording --format spikeglx
  python examples/test_my_recording.py --path session.nwb --format nwb
  python examples/test_my_recording.py --path /path/to/folder --format openephys --sorter mountainsort5
  python examples/test_my_recording.py --path synthetic          # no real data? smoke test

Formats: spikeglx | nwb | openephys | blackrock | intan | plexon | synthetic
Sorters: mountainsort5 (CPU, safest first test) | kilosort4 (GPU, Neuropixels) |
         spykingcircus2 | tridesclous2 — run `spikesort sorters` / list_sorters first.

What it does: load -> inspect -> preprocess (bandpass 300-6000 + CMR, bad-ch removal)
-> sort -> QC metrics -> prints unit table -> exports spike times CSV next to this script's output folder.
It never modifies your original recording.
"""
import argparse, sys, json
sys.path.insert(0, "src")
from spikesort import core

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--format", default="auto", choices=["auto","synthetic","spikeglx","nwb","openephys","blackrock","intan","plexon","plexon2"])
    ap.add_argument("--sorter", default="mountainsort5")
    ap.add_argument("--inspect-only", action="store_true", help="Only load + inspect, don't sort (best first step for a new format)")
    ap.add_argument("--max-seconds", type=float, default=None, help="Huge file? Test on only the first N seconds (e.g. 300 = 5 min) before sorting the whole session")
    args = ap.parse_args()

    print(f"1) Loading {args.path} (format={args.format}) ...")
    rec = core.load_recording(args.path, args.format)
    print(f"   OK: {rec['num_channels']} channels, {rec['sampling_frequency']} Hz, {rec['duration_s']:.1f} s, id={rec['id']}")
    if args.max_seconds and rec["duration_s"] > args.max_seconds:
        rec = core.slice_recording(rec["id"], max_seconds=args.max_seconds)
        print(f"   Sliced for quick test: first {rec['duration_s']:.0f} s, id={rec['id']}")
    print(f"   Sorters available: {core.list_sorters()}")

    if args.inspect_only:
        print("Inspect-only mode — loading works. Now re-run without --inspect-only to sort.")
        return

    print("2) Preprocessing (bandpass 300-6000 Hz, common reference, bad-channel removal) ...")
    pp = core.preprocess_recording(rec["id"])
    print(f"   OK: preprocessed id={pp['id']}, channels now {pp['num_channels']}")

    print(f"3) Sorting with {args.sorter} (this can take minutes on real data) ...")
    out = core.run_sorting(pp["id"], sorter=args.sorter)
    print(f"   {json.dumps(out, indent=2)}")

    print("4) Quality metrics:")
    metrics = core.compute_quality_metrics(out["sorting_id"])
    good = [m for m in metrics if m["snr"] >= 5 and m["isi_violation_ratio"] <= 0.02]
    for m in metrics:
        print(f"   unit {m['unit_id']:>4}  spikes={m['n_spikes']:>6}  {m['firing_rate_hz']} Hz  SNR={m['snr']}  ISIviol={m['isi_violation_ratio']}  label={m['label']}")
    print(f"   -> {len(good)}/{len(metrics)} units pass SNR>=5 & ISIviol<=0.02")

    print("5) Exporting spike times CSV ...")
    exp = core.export_sorting(out["sorting_id"], format="csv")
    print(f"   Exported: {exp['exported_to']}")
    print("\nDone. Next: open the web UI (uvicorn spikesort.api:app --port 8000) or connect your agent via MCP and ask it to curate this sorting.")

if __name__ == "__main__":
    main()
