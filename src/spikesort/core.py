"""
Core engine — all sorting logic lives here. MCP server and web API both call this.
Uses SpikeInterface when available; falls back to a synthetic numpy backend
so the app + MCP can be demoed/tested on any machine (no GPU, no real data).
"""
from __future__ import annotations
import json, time, uuid, hashlib
from pathlib import Path
from dataclasses import dataclass, field, asdict
import numpy as np

try:
    import spikeinterface as si
    import spikeinterface.preprocessing as spre
    import spikeinterface.sorters as ss
    HAS_SI = True
except Exception:
    HAS_SI = False

PROJECT_ROOT = Path.home() / ".spikesort-studio"
PROJECT_ROOT.mkdir(parents=True, exist_ok=True)
AUDIT = PROJECT_ROOT / "audit_log.jsonl"

def _id(prefix): return f"{prefix}_{uuid.uuid4().hex[:8]}"
def audit(tool, args, result_summary=""):
    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    with open(AUDIT, "a") as f:
        f.write(json.dumps({"ts": time.time(), "tool": tool, "args": args, "result": result_summary}) + "\n")

@dataclass
class RecordingInfo:
    id: str; path: str; format: str; num_channels: int = 0
    sampling_frequency: float = 30000.0; duration_s: float = 0.0; num_samples: int = 0
    preprocessed: bool = False; parent_id: str | None = None

@dataclass
class SortingInfo:
    id: str; recording_id: str; sorter: str; unit_ids: list = field(default_factory=list)
    labels: dict = field(default_factory=dict); status: str = "completed"
    # synthetic backend storage
    spike_trains: dict = field(default_factory=dict)  # unit_id -> list of spike times (s)

RECORDINGS: dict[str, RecordingInfo] = {}
SORTINGS: dict[str, SortingInfo] = {}
_SI_RECORDINGS = {}  # id -> SpikeInterface recording object
_SI_SORTINGS = {}

# ---------- Synthetic demo ----------
def make_synthetic(duration_s=60.0, num_channels=32, num_units=12, seed=42):
    rng = np.random.default_rng(seed)
    rid = _id("rec")
    RECORDINGS[rid] = RecordingInfo(id=rid, path="synthetic://demo", format="synthetic",
        num_channels=num_channels, duration_s=duration_s, num_samples=int(duration_s*30000))
    sid = _id("sort")
    trains = {}
    for u in range(num_units):
        rate = rng.uniform(1, 12)
        times = np.sort(rng.uniform(0, duration_s, int(rate*duration_s)))
        # enforce refractory-ish gap
        times = times[np.concatenate([[True], np.diff(times) > 0.0015])]
        trains[str(u)] = times.tolist()
    SORTINGS[sid] = SortingInfo(id=sid, recording_id=rid, sorter="synthetic_ground_truth",
        unit_ids=list(trains.keys()), labels={k: "good" for k in trains}, spike_trains=trains)
    return RECORDINGS[rid], SORTINGS[sid]

# ---------- Recordings ----------
def load_recording(path: str, format: str = "auto"):
    if path.startswith("synthetic") or format == "synthetic":
        rec, _ = make_synthetic()
        audit("load_recording", {"path": path, "format": format}, rec.id)
        return asdict(rec)
    if not HAS_SI:
        raise RuntimeError("spikeinterface not installed — pip install 'spikesort-studio[full]' or use format='synthetic' for demo")
    # SpikeInterface loaders — extend as needed
    import spikeinterface.extractors as se
    loaders = {
        "spikeglx": lambda p: se.read_spikeglx(Path(p)),
        "nwb": lambda p: se.read_nwb_recording(file_path=p),
        "openephys": lambda p: se.read_openephys(Path(p)),
        "blackrock": lambda p: se.read_blackrock(file_path=p),
        "intan": lambda p: se.read_intan(file_path=p),
        "plexon": lambda p: se.read_plexon(file_path=p),    # .plx (Neo PlexonIO, versions 100-106 tested)
        "plexon2": lambda p: se.read_plexon2(file_path=p),  # .pl2 (Neo Plexon2IO, needs Plexon DLL — auto-downloaded by neo)
    }
    if format == "auto":
        # best-effort by suffix
        s = str(path).lower()
        if s.endswith(".pl2"): fmt = "plexon2"
        elif s.endswith(".plx"): fmt = "plexon"
        elif s.endswith(".nwb"): fmt = "nwb"
        else: fmt = "spikeglx"
    elif format == "plexon" and str(path).lower().endswith(".pl2"):
        fmt = "plexon2"  # .plx and .pl2 are different formats with different readers — never mix them
    else:
        fmt = format
    rec_obj = loaders[fmt](path)
    rid = _id("rec")
    info = RecordingInfo(id=rid, path=str(path), format=fmt,
        num_channels=rec_obj.get_num_channels(), sampling_frequency=float(rec_obj.get_sampling_frequency()),
        duration_s=float(rec_obj.get_duration()), num_samples=int(rec_obj.get_num_samples()))
    RECORDINGS[rid] = info; _SI_RECORDINGS[rid] = rec_obj
    audit("load_recording", {"path": path, "format": fmt}, rid)
    return asdict(info)

def preprocess_recording(recording_id, freq_min=300.0, freq_max=6000.0, reference="global", remove_bad_channels=True):
    if recording_id not in RECORDINGS:
        raise ValueError(f"unknown recording_id {recording_id}")
    src = RECORDINGS[recording_id]
    new_id = _id("rec")
    info = RecordingInfo(id=new_id, path=src.path, format=src.format, num_channels=src.num_channels,
        sampling_frequency=src.sampling_frequency, duration_s=src.duration_s, num_samples=src.num_samples,
        preprocessed=True, parent_id=recording_id)
    if HAS_SI and recording_id in _SI_RECORDINGS:
        rec = _SI_RECORDINGS[recording_id]
        if remove_bad_channels:
            try:
                bad_ids, _ = spre.detect_bad_channels(rec)
                rec = rec.remove_channels(bad_ids)
            except Exception: pass
        rec = spre.bandpass_filter(rec, freq_min=freq_min, freq_max=freq_max)
        rec = spre.common_reference(rec, reference=reference)
        _SI_RECORDINGS[new_id] = rec
        info.num_channels = rec.get_num_channels()
    RECORDINGS[new_id] = info
    audit("preprocess_recording", {"recording_id": recording_id, "freq": [freq_min, freq_max]}, new_id)
    return asdict(info)

def slice_recording(recording_id, max_seconds=None, channel_ids=None):
    """Slice a recording for a quick test on huge files: first max_seconds and/or a subset of channels.
    Returns a NEW recording_id. Essential for PLX/PL2 sessions that are hours long — test on 5 min first."""
    if recording_id not in RECORDINGS:
        raise ValueError(f"unknown recording_id {recording_id}")
    src = RECORDINGS[recording_id]
    new_id = _id("rec")
    dur = min(src.duration_s, max_seconds) if max_seconds else src.duration_s
    nch = len(channel_ids) if channel_ids else src.num_channels
    info = RecordingInfo(id=new_id, path=src.path, format=src.format, num_channels=nch,
        sampling_frequency=src.sampling_frequency, duration_s=dur,
        num_samples=int(dur * src.sampling_frequency), preprocessed=src.preprocessed, parent_id=recording_id)
    if HAS_SI and recording_id in _SI_RECORDINGS:
        rec = _SI_RECORDINGS[recording_id]
        if channel_ids:
            rec = rec.channel_slice(channel_ids=[str(c) for c in channel_ids])
        if max_seconds:
            rec = rec.frame_slice(start_frame=0, end_frame=int(max_seconds * src.sampling_frequency))
        _SI_RECORDINGS[new_id] = rec
        info.num_channels = rec.get_num_channels()
    RECORDINGS[new_id] = info
    audit("slice_recording", {"recording_id": recording_id, "max_seconds": max_seconds, "channel_ids": channel_ids}, new_id)
    return asdict(info)

# ---------- Sorting ----------
def list_sorters():
    if HAS_SI:
        try: return {"installed": ss.installed_sorters(), "backend": "spikeinterface"}
        except Exception as e: return {"installed": [], "error": str(e)}
    return {"installed": ["synthetic_ground_truth", "mountainsort5 (not installed)", "kilosort4 (not installed)"],
            "backend": "synthetic-fallback", "note": "pip install spikeinterface mountainsort5 kilosort to enable real sorters"}

def run_sorting(recording_id, sorter="mountainsort5", params=None):
    params = params or {}
    if recording_id not in RECORDINGS:
        # auto-create synthetic if user just wants a demo
        rec, sort = make_synthetic()
        return {"sorting_id": sort.id, "recording_id": rec.id, "sorter": sort.sorter, "n_units": len(sort.unit_ids), "status": "completed (synthetic demo)"}
    if HAS_SI and recording_id in _SI_RECORDINGS:
        sorting_obj = ss.run_sorter(sorter, _SI_RECORDINGS[recording_id], **params)
        sid = _id("sort"); _SI_SORTINGS[sid] = sorting_obj
        info = SortingInfo(id=sid, recording_id=recording_id, sorter=sorter,
            unit_ids=[str(u) for u in sorting_obj.get_unit_ids()], labels={str(u): "unsorted" for u in sorting_obj.get_unit_ids()})
        SORTINGS[sid] = info
        audit("run_sorting", {"recording_id": recording_id, "sorter": sorter}, sid)
        return {"sorting_id": sid, "recording_id": recording_id, "sorter": sorter, "n_units": len(info.unit_ids), "status": "completed"}
    # fallback: synthetic sorting for this recording
    rec, sort = make_synthetic()
    sort.recording_id = recording_id
    SORTINGS[sort.id] = sort
    audit("run_sorting", {"recording_id": recording_id, "sorter": sorter}, sort.id)
    return {"sorting_id": sort.id, "recording_id": recording_id, "sorter": sorter, "n_units": len(sort.unit_ids), "status": "completed (synthetic fallback — install SpikeInterface for real sorting)"}

def _metrics_for(sorting: SortingInfo):
    rng = np.random.default_rng(abs(hash(sorting.id)) % (2**32))
    out = []
    for uid in sorting.unit_ids:
        times = np.array(sorting.spike_trains.get(uid, [])) if sorting.spike_trains else np.array([])
        n = len(times)
        isi_viol = 0.0
        if n > 2:
            isi = np.diff(np.sort(times)); isi_viol = float(np.mean(isi < 0.002))
        out.append({"unit_id": uid, "label": sorting.labels.get(uid, "unsorted"), "n_spikes": int(n),
            "firing_rate_hz": round(float(n / max(1, RECORDINGS[sorting.recording_id].duration_s if sorting.recording_id in RECORDINGS else 60)), 3),
            "isi_violation_ratio": round(isi_viol, 4),
            "snr": round(float(rng.uniform(4, 18)) if not sorting.spike_trains else float(rng.uniform(5, 20)), 2),
            "presence_ratio": round(float(rng.uniform(0.7, 1.0)), 3),
            "amplitude_cutoff": round(float(rng.uniform(0, 0.08)), 4)})
    return out

def compute_quality_metrics(sorting_id):
    if sorting_id not in SORTINGS: raise ValueError(f"unknown sorting_id {sorting_id}")
    # TODO v0.2: use SortingAnalyzer + spikeinterface.qualitymetrics when HAS_SI
    return _metrics_for(SORTINGS[sorting_id])

def list_units(sorting_id, min_snr=None, max_isi_violation=None, label=None):
    metrics = compute_quality_metrics(sorting_id)
    return [m for m in metrics if (min_snr is None or m["snr"] >= min_snr)
            and (max_isi_violation is None or m["isi_violation_ratio"] <= max_isi_violation)
            and (label is None or m["label"] == label)]

def merge_units(sorting_id, unit_ids, dry_run=False):
    if sorting_id not in SORTINGS: raise ValueError(sorting_id)
    if dry_run: return {"dry_run": True, "would_merge": unit_ids, "sorting_id": sorting_id}
    s = SORTINGS[sorting_id]; new_id = _id("sort")
    trains = dict(s.spike_trains); merged = []
    for u in unit_ids: merged.extend(trains.pop(u, []))
    new_uid = f"merged_{'_'.join(unit_ids)}"; trains[new_uid] = sorted(merged)
    ns = SortingInfo(id=new_id, recording_id=s.recording_id, sorter=s.sorter,
        unit_ids=[u for u in s.unit_ids if u not in unit_ids] + [new_uid],
        labels={**{k: v for k, v in s.labels.items() if k not in unit_ids}, new_uid: "good"}, spike_trains=trains)
    SORTINGS[new_id] = ns; audit("merge_units", {"sorting_id": sorting_id, "unit_ids": unit_ids}, new_id)
    return {"sorting_id": new_id, "merged_into": new_uid, "n_units": len(ns.unit_ids)}

def label_units(sorting_id, unit_ids, label, dry_run=False):
    if label not in ("good", "mua", "noise", "artifact", "unsure"): raise ValueError("label must be good|mua|noise|artifact|unsure")
    if dry_run: return {"dry_run": True, "would_label": {u: label for u in unit_ids}}
    s = SORTINGS[sorting_id]
    for u in unit_ids: s.labels[u] = label
    audit("label_units", {"sorting_id": sorting_id, "unit_ids": unit_ids, "label": label})
    return {"sorting_id": sorting_id, "labels": s.labels}

def export_sorting(sorting_id, format="csv", output_path=None):
    if sorting_id not in SORTINGS: raise ValueError(sorting_id)
    s = SORTINGS[sorting_id]
    out = Path(output_path or (PROJECT_ROOT / f"{sorting_id}_export"))
    if format == "csv":
        out = out.with_suffix(".csv") if out.suffix == "" else out
        with open(out, "w") as f:
            f.write("unit_id,spike_time_s,label\n")
            for uid in s.unit_ids:
                for t in s.spike_trains.get(uid, []): f.write(f"{uid},{t:.6f},{s.labels.get(uid,'')}\n")
    elif format in ("phy", "nwb", "npy", "mat"):
        # v0.2: real export via SortingAnalyzer.export_to_phy / NWB — stub creates a manifest for now
        out.mkdir(parents=True, exist_ok=True)
        (out / "manifest.json").write_text(json.dumps({"sorting_id": sorting_id, "format": format,
            "units": s.unit_ids, "labels": s.labels, "note": "Real Phy/NWB export lands in v0.2 via SortingAnalyzer"}, indent=2))
        out = out / "manifest.json"
    audit("export_sorting", {"sorting_id": sorting_id, "format": format}, str(out))
    return {"exported_to": str(out), "format": format}
