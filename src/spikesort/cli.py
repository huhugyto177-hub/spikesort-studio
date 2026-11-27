import sys, json
from . import core

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if cmd == "demo":
        rec, sort = core.make_synthetic()
        print(f"Recording: {rec.id}  {rec.num_channels}ch  {rec.duration_s}s")
        print(f"Sorting:   {sort.id}  sorter={sort.sorter}  units={len(sort.unit_ids)}")
        for m in core.compute_quality_metrics(sort.id):
            print(f"  unit {m['unit_id']:>3}  spikes={m['n_spikes']:>5}  rate={m['firing_rate_hz']}Hz  SNR={m['snr']}  ISIviol={m['isi_violation_ratio']}")
        print("\nMCP: python -m spikesort.mcp_server   |   Web: uvicorn spikesort.api:app --port 8000")
    elif cmd == "sorters":
        print(json.dumps(core.list_sorters(), indent=2))
    else:
        print("usage: spikesort [demo|sorters]")

if __name__ == "__main__":
    main()
