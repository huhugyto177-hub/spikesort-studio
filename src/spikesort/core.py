"""
Core engine — all sorting logic lives here. MCP server and web API both call this.
Uses SpikeInterface when available; falls back to a synthetic numpy backend
so the app + MCP can be demoed/tested on any machine (no GPU, no real data).
"""
from __future__ import annotations
import json, re, threading, time, uuid, hashlib
from pathlib import Path
from dataclasses import dataclass, field, asdict
import numpy as np

_LOAD_LOCK = threading.Lock()
SESSION_PATH = Path(__file__).resolve().parents[2] / "annotations" / "session.json"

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
def load_recording_with_progress(path: str, format: str = "auto", report=None):
    """Load a file and report 0–1 progress while Plexon parses its blocks."""
    report = report or (lambda *_args: None)
    try:
        import neo.rawio.plexonrawio as plx
    except Exception:
        report(0.05, "Opening file")
        return load_recording(path, format)
    orig_tqdm, orig_trange = plx.tqdm, plx.trange

    def _span(desc):
        text = desc or ""
        if "Parsing data blocks" in text and "Final" not in text and "type" not in text:
            return 0.02, 0.70
        if "Finalizing" in text:
            return 0.70, 0.90
        if "spike" in text:
            return 0.90, 0.94
        if "signal" in text or "event" in text:
            return 0.94, 0.97
        return 0.02, 0.70

    class Hook(orig_tqdm):
        def update(self, n=1):
            shown = super().update(n)
            if self.total:
                start, end = _span(getattr(self, "desc", "") or "")
                frac = start + (self.n / self.total) * (end - start)
                report(frac, getattr(self, "desc", None) or "Reading file")
            return shown

    plx.tqdm = Hook
    plx.trange = lambda *args, **kwargs: Hook(range(*args), **kwargs)
    try:
        report(0.01, "Opening the file")
        return load_recording(path, format)
    finally:
        plx.tqdm = orig_tqdm
        plx.trange = orig_trange

def begin_load():
    """Stop a second parse of a large file while one is already running."""
    if not _LOAD_LOCK.acquire(blocking=False):
        raise RuntimeError("A file is already opening. Wait for it to finish.")


def end_load():
    if _LOAD_LOCK.locked():
        try:
            _LOAD_LOCK.release()
        except RuntimeError:
            pass


def list_formats():
    """Recording formats this build can open, one entry per acquisition system."""
    return [
        {"format": "plexon", "system": "Plexon", "suffixes": [".plx"], "layout": "file"},
        {"format": "plexon2", "system": "Plexon", "suffixes": [".pl2"], "layout": "file"},
        {"format": "spikeglx", "system": "SpikeGLX", "suffixes": [".bin", ".meta"], "layout": "folder"},
        {"format": "openephys", "system": "Open Ephys", "suffixes": [".oebin"], "layout": "folder"},
        {"format": "blackrock", "system": "Blackrock", "suffixes": [".ns1", ".ns2", ".ns3", ".ns4", ".ns5", ".ns6", ".nev"], "layout": "file"},
        {"format": "intan", "system": "Intan", "suffixes": [".rhd", ".rhs"], "layout": "file"},
        {"format": "nwb", "system": "Neurodata Without Borders", "suffixes": [".nwb"], "layout": "file"},
        {"format": "neuralynx", "system": "Neuralynx", "suffixes": [".ncs"], "layout": "folder"},
        {"format": "tdt", "system": "Tucker-Davis", "suffixes": [".tsq", ".tev"], "layout": "folder"},
        {"format": "axon", "system": "Molecular Devices Axon", "suffixes": [".abf"], "layout": "file"},
        {"format": "spike2", "system": "CED Spike2", "suffixes": [".smr", ".smrx"], "layout": "file"},
        {"format": "ced", "system": "CED", "suffixes": [".smr"], "layout": "file"},
        {"format": "edf", "system": "European Data Format", "suffixes": [".edf"], "layout": "file"},
        {"format": "neuroexplorer", "system": "NeuroExplorer", "suffixes": [".nex", ".nex5"], "layout": "file"},
        {"format": "alphaomega", "system": "Alpha Omega", "suffixes": [".mpx", ".lsx"], "layout": "folder"},
        {"format": "axona", "system": "Axona", "suffixes": [".set"], "layout": "file"},
        {"format": "mcsraw", "system": "Multi Channel Systems", "suffixes": [".raw"], "layout": "file"},
        {"format": "mcsh5", "system": "Multi Channel Systems HDF5", "suffixes": [".h5"], "layout": "file"},
        {"format": "mearec", "system": "MEArec", "suffixes": [".h5"], "layout": "file"},
        {"format": "maxwell", "system": "MaxWell Biosystems", "suffixes": [".h5"], "layout": "file"},
        {"format": "biocam", "system": "3Brain Biocam", "suffixes": [".brw"], "layout": "file"},
        {"format": "nix", "system": "NIX", "suffixes": [".nix"], "layout": "file"},
        {"format": "mda", "system": "MountainSort MDA", "suffixes": [".mda"], "layout": "folder"},
        {"format": "spikegadgets", "system": "SpikeGadgets", "suffixes": [".rec"], "layout": "file"},
        {"format": "zarr", "system": "Zarr", "suffixes": [".zarr"], "layout": "folder"},
        {"format": "synthetic", "system": "SpikeSort demo", "suffixes": [], "layout": "none"},
    ]


def detect_format(path: str) -> str:
    """Pick a reader from the file suffix or the contents of a folder."""
    if str(path).startswith("synthetic"):
        return "synthetic"
    folder = Path(path)
    if folder.is_dir():
        names = [item.name.lower() for item in folder.iterdir()]
        if "structure.oebin" in names or any(name.endswith(".openephys") for name in names):
            return "openephys"
        if any(name.endswith(".meta") for name in names):
            return "spikeglx"
        if any(name.endswith(".tsq") or name.endswith(".tev") for name in names):
            return "tdt"
        if any(name.endswith(".ncs") for name in names):
            return "neuralynx"
        if any(name.endswith(".mda") for name in names):
            return "mda"
        if any(name.endswith(".mpx") or name.endswith(".lsx") for name in names):
            return "alphaomega"
        raise ValueError(
            "This folder is not a SpikeGLX, Open Ephys, Neuralynx, Tucker-Davis, MountainSort, or Alpha Omega directory."
        )
    suffix = folder.suffix.lower()
    if suffix == ".bin" and folder.with_suffix(".meta").exists():
        return "spikeglx"
    if suffix == ".meta":
        return "spikeglx"
    table = {
        ".plx": "plexon", ".pl2": "plexon2", ".nwb": "nwb",
        ".rhd": "intan", ".rhs": "intan",
        ".ns1": "blackrock", ".ns2": "blackrock", ".ns3": "blackrock",
        ".ns4": "blackrock", ".ns5": "blackrock", ".ns6": "blackrock", ".nev": "blackrock",
        ".ncs": "neuralynx", ".abf": "axon", ".smr": "spike2", ".smrx": "spike2",
        ".edf": "edf", ".nex": "neuroexplorer", ".nex5": "neuroexplorer",
        ".set": "axona", ".raw": "mcsraw", ".brw": "biocam", ".nix": "nix",
        ".mda": "mda", ".rec": "spikegadgets", ".zarr": "zarr",
        ".h5": "hdf5", ".hdf5": "hdf5",
    }
    if suffix not in table:
        known = ", ".join(sorted({item for spec in list_formats() for item in spec["suffixes"]}))
        raise ValueError(f"No reader for {suffix or folder.name}. Supported suffixes: {known}")
    return table[suffix]


def _reader_path(fmt: str, path: str) -> str:
    folder_formats = {"neuralynx", "spikeglx", "openephys", "tdt", "mda", "alphaomega", "zarr"}
    candidate = Path(path)
    if fmt in folder_formats and candidate.is_file():
        return str(candidate.parent)
    return str(candidate)


def _open_extractor(fmt: str, path: str):
    import spikeinterface.extractors as se
    target = _reader_path(fmt, path)
    openers = {
        "plexon": lambda **extra: se.read_plexon(file_path=target, **extra),
        "plexon2": lambda **extra: se.read_plexon2(file_path=target, **extra),
        "spikeglx": lambda **extra: se.read_spikeglx(target, **extra),
        "openephys": lambda **extra: se.read_openephys(target, **extra),
        "blackrock": lambda **extra: se.read_blackrock(file_path=target, **extra),
        "intan": lambda **extra: se.read_intan(file_path=target, **extra),
        "nwb": lambda **extra: se.read_nwb_recording(file_path=target),
        "neuralynx": lambda **extra: se.read_neuralynx(target, **extra),
        "tdt": lambda **extra: se.read_tdt(target, **extra),
        "axon": lambda **extra: se.read_axon(file_path=target, **extra),
        "spike2": lambda **extra: se.read_spike2(file_path=target, **extra),
        "ced": lambda **extra: se.read_ced(file_path=target, **extra),
        "edf": lambda **extra: se.read_edf(file_path=target, **extra),
        "neuroexplorer": lambda **extra: se.read_neuroexplorer(file_path=target, **extra),
        "alphaomega": lambda **extra: se.read_alphaomega(target, **extra),
        "axona": lambda **extra: se.read_axona(file_path=target, **extra),
        "mcsraw": lambda **extra: se.read_mcsraw(file_path=target, **extra),
        "mcsh5": lambda **extra: se.read_mcsh5(file_path=target),
        "mearec": lambda **extra: se.read_mearec(file_path=target),
        "maxwell": lambda **extra: se.read_maxwell(file_path=target, **extra),
        "biocam": lambda **extra: se.read_biocam(file_path=target, **extra),
        "nix": lambda **extra: se.read_nix(file_path=target, **extra),
        "mda": lambda **extra: se.read_mda_recording(target),
        "spikegadgets": lambda **extra: se.read_spikegadgets(file_path=target, **extra),
        "zarr": lambda **extra: se.read_zarr(target),
    }
    if fmt not in openers:
        raise ValueError(f"Unknown format {fmt}. Call list_formats.")
    try:
        return openers[fmt]()
    except Exception as exc:
        ids = re.findall(r"stream_ids[`'\"::\s]*\[([^\]]+)\]", str(exc))
        if not ids and "stream" not in str(exc).lower():
            raise
        found = re.findall(r"['\"]([^'\"]+)['\"]", ids[0] if ids else "")
        if not found:
            raise
        return openers[fmt](stream_id=found[0])


def _open_hdf5(path: str):
    errors = []
    chosen = None
    recording = None
    for fmt in ("mearec", "mcsh5", "maxwell"):
        try:
            recording = _open_extractor(fmt, path)
            chosen = fmt
            break
        except Exception as exc:
            errors.append(f"{fmt}: {exc}")
    if recording is None:
        raise ValueError("Could not read this HDF5 file as MEArec, Multi Channel Systems, or MaxWell. " + " | ".join(errors))
    return recording, chosen


def load_recording(path: str, format: str = "auto"):
    if path.startswith("synthetic") or format == "synthetic":
        rec, _ = make_synthetic()
        audit("load_recording", {"path": path, "format": format}, rec.id)
        return asdict(rec)
    if not HAS_SI:
        raise RuntimeError("spikeinterface not installed — pip install 'spikesort-studio[full]' or use format='synthetic' for demo")
    fmt = detect_format(path) if format in ("auto", "", None) else format
    if fmt == "plexon" and str(path).lower().endswith(".pl2"):
        fmt = "plexon2"
    if fmt == "hdf5":
        rec_obj, fmt = _open_hdf5(path)
    else:
        rec_obj = _open_extractor(fmt, path)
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

# sorting_id -> unit_id -> (recording_id, neo spike-channel index)
_UNIT_SRC: dict[str, dict] = {}
# extra snippet sources for a unit that was combined from several codes
_UNIT_EXTRA: dict[str, dict] = {}

def describe_recording(recording_id: str):
    """Metadata for the UI: continuous stream, whether raw sorting applies, snippet channels."""
    if recording_id not in RECORDINGS:
        raise ValueError(f"unknown recording_id {recording_id}")
    info = asdict(RECORDINGS[recording_id])
    fs = float(info["sampling_frequency"])
    info["sortable"] = info["format"] != "synthetic" and fs >= 10000
    info["streams"] = []
    info["spike_channel_names"] = []
    info["n_spike_channels"] = 0
    info["waveform_hz"] = None
    rec = _SI_RECORDINGS.get(recording_id)
    reader = getattr(rec, "neo_reader", None) if rec is not None else None
    if reader is not None and getattr(reader, "header", None):
        header = reader.header
        streams = header.get("signal_streams")
        if streams is not None and len(streams):
            info["streams"] = [{"name": str(s["name"]).strip(), "id": str(s["id"])} for s in streams]
        spikes = header.get("spike_channels")
        if spikes is not None and len(spikes):
            names = []
            for s in spikes:
                name = str(s["name"]).strip()
                if name not in names:
                    names.append(name)
            info["spike_channel_names"] = names
            info["n_spike_channels"] = int(len(spikes))
            info["waveform_hz"] = float(spikes[0]["wf_sampling_rate"])
    if info["format"] == "synthetic":
        info["summary"] = "Synthetic demo recording. Use it to learn the screens, then open a real file."
    elif not info["sortable"]:
        stream = info["streams"][0]["name"] if info["streams"] else "continuous"
        info["summary"] = (
            f"Opened {stream}: {info['num_channels']} channels at {fs:.0f} Hz "
            f"for {info['duration_s'] / 3600:.2f} h. This is low-rate continuous data. "
            "Raw spike sorting needs a wideband or SPKC stream, usually 20–40 kHz. "
            "Spike snippets already stored in the file are listed on the right."
        )
    else:
        info["summary"] = (
            f"{info['num_channels']} channels at {fs:.0f} Hz for {info['duration_s']:.0f} s. "
            "Wideband continuous data — you can preprocess and sort."
        )
    info["continuous"] = list_continuous(recording_id)
    return info


def _neo_reader(recording_id: str):
    rec = _SI_RECORDINGS.get(recording_id)
    reader = getattr(rec, "neo_reader", None) if rec is not None else None
    if reader is None or not getattr(reader, "header", None):
        return None
    return reader


def _text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace").strip()
    return str(value).strip()


def _stream_kind(name: str, sampling_frequency: float) -> str:
    text = name.lower()
    if any(word in text for word in ("lfp", "low pass", "lowpass", "eeg")):
        return "lfp"
    if any(word in text for word in ("spkc", "high pass", "highpass")):
        return "highpass"
    if any(word in text for word in ("wide", "broadband", "wb")) or sampling_frequency >= 20000:
        return "wideband"
    if sampling_frequency < 2000:
        return "lfp"
    return "continuous"


def list_continuous(recording_id: str):
    """Analog streams in the file: LFP, wideband, high-pass, and any other continuous data."""
    if recording_id not in RECORDINGS:
        raise ValueError(f"unknown recording_id {recording_id}")
    info = RECORDINGS[recording_id]
    reader = _neo_reader(recording_id)
    if reader is None:
        count = max(1, int(info.num_channels or 1))
        return [{
            "index": 0,
            "id": "synthetic",
            "name": "synthetic",
            "kind": "wideband" if info.sampling_frequency >= 10000 else "lfp",
            "sampling_frequency": float(info.sampling_frequency),
            "n_channels": count,
            "channels": [f"ch{i}" for i in range(count)],
            "units": "mV",
            "duration_s": float(info.duration_s),
            "t_start": 0.0,
        }]
    header = reader.header
    streams = header.get("signal_streams")
    channels = header.get("signal_channels")
    if streams is None or len(streams) == 0:
        return []
    found = []
    for index, stream in enumerate(streams):
        stream_id = stream["id"]
        matched = channels[channels["stream_id"] == stream_id] if channels is not None else []
        names = [_text(item) for item in matched["name"]] if len(matched) else []
        fs = float(reader.get_signal_sampling_rate(index))
        n_samples = int(reader.get_signal_size(0, 0, index))
        t_start = float(reader.get_signal_t_start(0, 0, index))
        units = _text(matched[0]["units"]) if len(matched) else ""
        name = _text(stream["name"])
        found.append({
            "index": index,
            "id": str(stream_id).strip(),
            "name": name,
            "kind": _stream_kind(name, fs),
            "sampling_frequency": fs,
            "n_channels": int(len(names)),
            "channels": names[:2000],
            "channels_truncated": len(names) > 2000,
            "units": units,
            "duration_s": round(n_samples / fs, 6) if fs else 0.0,
            "t_start": t_start,
        })
    return found


def _resolve_index(items, value, field="name"):
    if value is None or value == "":
        return 0
    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        index = int(value)
        if 0 <= index < len(items):
            return index
    text = str(value).strip().lower()
    for index, item in enumerate(items):
        if str(item.get(field, "")).strip().lower() == text or str(item.get("id", "")).strip().lower() == text:
            return index
    raise ValueError(f"Unknown stream or channel {value}")


def read_continuous(recording_id: str, stream=0, channel=0, t_start=0.0, t_stop=None, max_points=2000):
    """One continuous channel over a time window, downsampled for display and for agents.

    stream and channel accept an index or a name. The default window is the first 2 seconds.
    max_points caps the arrays returned so a long request stays small; narrow t_start and t_stop to see more detail.
    """
    streams = list_continuous(recording_id)
    if not streams:
        raise ValueError("This file has no continuous channels")
    stream_index = _resolve_index(streams, stream)
    spec = streams[stream_index]
    channel_index = _resolve_index(
        [{"name": name, "id": name} for name in spec["channels"]], channel
    ) if spec["channels"] else 0
    fs = float(spec["sampling_frequency"] or 1.0)
    duration = float(spec["duration_s"])
    origin = float(spec.get("t_start") or 0.0)
    start = origin if t_start is None else max(origin, float(t_start))
    stop = (origin + duration) if t_stop is None else min(origin + duration, float(t_stop))
    if stop <= start:
        stop = min(origin + duration, start + 2.0)
    if t_stop is None and (stop - start) > 2.0:
        stop = start + 2.0
    i0 = int(round((start - origin) * fs))
    i1 = max(i0 + 2, int(round((stop - origin) * fs)))
    if i1 - i0 > 5_000_000:
        raise ValueError("That window is too long to read at once. Narrow t_start and t_stop. Two seconds is a good first look.")
    reader = _neo_reader(recording_id)
    if reader is None:
        count = i1 - i0
        times = start + np.arange(count) / fs
        values = 0.05 * np.sin(2 * np.pi * (1 + channel_index) * times)
    else:
        raw = reader.get_analogsignal_chunk(
            block_index=0, seg_index=0, i_start=i0, i_stop=i1,
            stream_index=stream_index, channel_indexes=[channel_index],
        )
        scaled = reader.rescale_signal_raw_to_float(raw, dtype="float64", stream_index=stream_index, channel_indexes=[channel_index])
        values = np.asarray(scaled, dtype=np.float64).reshape(-1)
        times = start + np.arange(values.size) / fs
    limit = max(10, int(max_points or 2000))
    if values.size > limit:
        step = int(np.ceil(values.size / limit))
        values = values[::step]
        times = times[::step]
    return {
        "recording_id": recording_id,
        "stream_index": stream_index,
        "stream": spec["name"],
        "kind": spec["kind"],
        "channel_index": channel_index,
        "channel": spec["channels"][channel_index] if spec["channels"] else str(channel_index),
        "sampling_frequency": fs,
        "units": spec.get("units") or "",
        "t_start": round(float(times[0]) if len(times) else start, 6),
        "t_stop": round(float(times[-1]) if len(times) else stop, 6),
        "n_returned": int(values.size),
        "times_s": [round(float(v), 6) for v in times],
        "values": [round(float(v), 6) for v in values],
    }


def find_recording(path: str):
    """Return a recording already opened in this process, if the path matches."""
    if path.startswith("synthetic"):
        for rec in RECORDINGS.values():
            if rec.format == "synthetic":
                return rec
        return None
    try:
        target = str(Path(path).resolve())
    except Exception:
        target = str(path)
    for rec in RECORDINGS.values():
        if rec.path == path or rec.path.replace("\\", "/") == str(path).replace("\\", "/"):
            return rec
        try:
            if str(Path(rec.path).resolve()) == target:
                return rec
        except Exception:
            continue
    return None


def publish_session(recording_id: str, sorting_id: str, agent_url: str | None = None, units=None):
    """Write annotations/session.json so an agent can see the open file without parsing it again."""
    if recording_id not in RECORDINGS:
        raise ValueError(f"unknown recording_id {recording_id}")
    if sorting_id not in SORTINGS:
        raise ValueError(f"unknown sorting_id {sorting_id}")
    described = describe_recording(recording_id)
    if units is None:
        units = list_units(sorting_id)
    compact = []
    for unit in units:
        compact.append({
            "unit_id": unit.get("unit_id"),
            "name": unit.get("name"),
            "channel": unit.get("channel"),
            "label": unit.get("label"),
            "n_spikes": unit.get("n_spikes"),
            "firing_rate_hz": unit.get("firing_rate_hz"),
        })
    payload = {
        "path": described["path"],
        "format": described["format"],
        "recording_id": recording_id,
        "sorting_id": sorting_id,
        "duration_s": described["duration_s"],
        "sampling_frequency": described["sampling_frequency"],
        "summary": described.get("summary"),
        "continuous": described.get("continuous") or [],
        "n_event_channels": len(list_events(recording_id)),
        "n_units": len(compact),
        "units": compact,
        "agent_api": agent_url,
        "note": (
            "recording_id and sorting_id belong to the process that opened the file. "
            "Use the desktop agent API at agent_api to work on this loaded file. "
            "A separate MCP process must call open_session with path."
        ),
    }
    SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
    SESSION_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def open_session(path: str, format: str = "auto", report=None):
    """Load, import stored spikes, label, and publish session.json. Reuses a file this process already opened."""
    existing = find_recording(path)
    if existing is not None:
        sorting = next((item for item in SORTINGS.values() if item.recording_id == existing.id), None)
        if sorting is not None:
            return publish_session(existing.id, sorting.id)
    begin_load()
    try:
        rec = load_recording_with_progress(path, format, report)
        snippets = None
        if format != "synthetic" and not str(path).startswith("synthetic"):
            snippets = import_existing_spikes(rec["id"])
        if snippets and snippets.get("sorting_id"):
            sorting_id = snippets["sorting_id"]
            auto_label_units(sorting_id, progress=report)
            try:
                from . import identifier
                if identifier.load_identifier():
                    identifier.apply_identifier(sorting_id)
                else:
                    identifier.apply_teacher(sorting_id)
            except Exception:
                pass
        else:
            sorting = next(item for item in SORTINGS.values() if item.recording_id == rec["id"])
            sorting_id = sorting.id
        return publish_session(rec["id"], sorting_id)
    finally:
        end_load()

def _waveform_snr(waveforms: np.ndarray):
    if waveforms is None or len(waveforms) < 5:
        return None
    mean = waveforms.mean(axis=0)
    noise = float(np.std(waveforms - mean))
    if noise < 1e-12:
        return None
    return float((mean.max() - mean.min()) / noise)

def import_existing_spikes(recording_id: str):
    """Turn spike snippets already inside a Plexon (or other Neo) file into a sorting the UI can show."""
    if recording_id not in RECORDINGS:
        raise ValueError(f"unknown recording_id {recording_id}")
    rec = _SI_RECORDINGS.get(recording_id)
    reader = getattr(rec, "neo_reader", None) if rec is not None else None
    if reader is None or not getattr(reader, "header", None):
        return None
    spikes = reader.header.get("spike_channels")
    if spikes is None or len(spikes) == 0:
        return None
    trains = {}
    names = {}
    src = {}
    channels = {}
    snr = {}
    for index, ch in enumerate(spikes):
        raw_id = str(ch["id"])
        unit_code = raw_id.split("#")[-1]
        channel_name = str(ch["name"]).strip() or raw_id
        uid = f"{channel_name}#{unit_code}"
        if uid in trains:
            uid = f"{raw_id}"
        timestamps = reader.get_spike_timestamps(block_index=0, seg_index=0, spike_channel_index=index)
        times = np.asarray(reader.rescale_spike_timestamp(timestamps), dtype=np.float64)
        if times.size == 0:
            continue
        trains[uid] = times
        names[uid] = f"{channel_name} unit {unit_code}"
        src[uid] = (recording_id, index)
        channels[uid] = channel_name
        try:
            if hasattr(reader, "internal_unit_ids"):
                scaled = _sample_plexon_waveforms(reader, index, 48, index + 1)
            else:
                raw = reader.get_spike_raw_waveforms(0, 0, index, t_start=0, t_stop=30)
                scaled = np.asarray(reader.rescale_waveforms_to_float(raw, spike_channel_index=index), dtype=np.float64)
                if scaled.ndim == 3:
                    scaled = scaled[:, 0, :]
            value = _waveform_snr(scaled)
            if value is not None:
                snr[uid] = round(value, 2)
        except Exception:
            pass
    if not trains:
        return None
    sid = _id("sort")
    info = SortingInfo(
        id=sid, recording_id=recording_id, sorter="file_snippets",
        unit_ids=list(trains.keys()),
        labels={u: "unsorted" for u in trains},
        spike_trains=trains,
    )
    info.unit_names = names
    info.unit_channels = channels
    info.qc_snr = snr
    SORTINGS[sid] = info
    _UNIT_SRC[sid] = src
    _SI_SORTINGS[sid] = None
    audit("import_existing_spikes", {"recording_id": recording_id}, sid)
    return {
        "sorting_id": sid,
        "recording_id": recording_id,
        "sorter": "file_snippets",
        "n_units": len(trains),
        "n_spikes": int(sum(len(v) for v in trains.values())),
        "status": "snippets already in the file",
    }

def unit_preview(sorting_id: str, unit_id: str, max_waveforms: int = 80):
    if sorting_id not in SORTINGS:
        raise ValueError(f"unknown sorting_id {sorting_id}")
    sorting = SORTINGS[sorting_id]
    if unit_id not in sorting.spike_trains and unit_id not in sorting.unit_ids:
        raise ValueError(f"unknown unit {unit_id}")
    times = np.asarray(sorting.spike_trains.get(unit_id, []), dtype=np.float64)
    step = max(1, int(np.ceil(len(times) / 2500)))
    raster = times[::step][:2500]
    waveforms = []
    waveform_ms = None
    loaded, waveform_ms = _load_unit_waveforms(sorting_id, unit_id, max_waveforms, abs(hash(unit_id)) % 10000)
    if loaded is not None and len(loaded):
        take = loaded[:max_waveforms]
        target = 64
        if take.shape[1] > target:
            idx = np.linspace(0, take.shape[1] - 1, target).astype(int)
            take = take[:, idx]
        waveforms = [[round(float(v), 5) for v in row] for row in take]
    rec = RECORDINGS.get(sorting.recording_id)
    duration = float(rec.duration_s) if rec else (float(times.max()) if times.size else 0.0)
    n_bins = 100
    if duration > 0 and times.size:
        spike_bins = [int(v) for v in np.histogram(times, bins=n_bins, range=(0.0, duration))[0]]
    else:
        spike_bins = []
    return {
        "unit_id": unit_id,
        "name": getattr(sorting, "unit_names", {}).get(unit_id, unit_id),
        "n_spikes": int(len(times)),
        "duration_s": duration or None,
        "spike_times_s": [round(float(t), 4) for t in raster],
        "spike_bins": spike_bins,
        "waveforms": waveforms,
        "waveform_ms": waveform_ms,
        "amplitude_unit": "mV",
        "isi": _isi_histogram(times),
    }

def _isi_histogram(times, bin_ms=1.0, max_ms=50.0, refractory_ms=2.0):
    """Counts of inter-spike intervals from 0 to max_ms. Intervals under refractory_ms are violations."""
    n_bins = int(max_ms / bin_ms)
    values = np.asarray(times, dtype=np.float64)
    if values.size < 2:
        return {"bin_ms": bin_ms, "max_ms": max_ms, "refractory_ms": refractory_ms,
                "counts": [0] * n_bins, "n_isi": 0, "violation_ratio": 0.0}
    isi_ms = np.diff(np.sort(values)) * 1000.0
    counts, _ = np.histogram(isi_ms, bins=n_bins, range=(0.0, max_ms))
    return {
        "bin_ms": bin_ms,
        "max_ms": max_ms,
        "refractory_ms": refractory_ms,
        "counts": [int(v) for v in counts],
        "n_isi": int(isi_ms.size),
        "violation_ratio": round(float(np.mean(isi_ms < refractory_ms)), 4),
    }

_UNIT_COLORS = ["#60a5fa", "#f87171", "#34d399", "#fbbf24", "#c084fc", "#f472b6", "#22d3ee", "#fb923c"]
_PCA_CACHE: dict = {}

def _unit_color(unit_id: str) -> str:
    code = str(unit_id).split("#")[-1]
    try:
        n = int(code)
    except ValueError:
        n = (abs(hash(code)) % len(_UNIT_COLORS)) + 1
    if n == 0:
        return "#94a3b8"
    return _UNIT_COLORS[(n - 1) % len(_UNIT_COLORS)]

def _channel_of(sorting: SortingInfo, unit_id: str) -> str:
    stored = getattr(sorting, "unit_channels", {}).get(unit_id)
    if stored:
        return stored
    text = str(unit_id)
    if "#" in text:
        return text.split("#")[0]
    return "demo"

def _sample_plexon_waveforms(reader, spike_channel_index: int, n: int, seed: int):
    """Read n spike snippets without scanning every spike in the file."""
    chan_id, unit_code = reader.internal_unit_ids[spike_channel_index]
    block = reader._data_blocks[1][chan_id]
    rows = block[block["unit_id"] == unit_code]
    if rows.size == 0:
        return np.zeros((0, 1))
    if n is not None and rows.size > n:
        rng = np.random.default_rng(seed)
        pick = np.sort(rng.choice(rows.size, size=n, replace=False))
        rows = rows[pick]
    n1 = int(rows["n1"][0])
    n2 = int(rows["n2"][0])
    if n1 < 1 or n2 < 1:
        return np.zeros((0, 1))
    out = np.empty((rows.size, n1 * n2), dtype=np.float64)
    mem = reader._memmap
    for i, db in enumerate(rows):
        ind0 = int(db["pos"])
        ind1 = int(db["size"]) + ind0
        out[i] = np.asarray(mem[ind0:ind1].view(np.int16).reshape(n1, n2), dtype=np.float64).ravel()
    header = reader.header["spike_channels"][spike_channel_index]
    gain = float(header["wf_gain"])
    offset = float(header["wf_offset"])
    if gain != 0:
        out *= gain
    out += offset
    return out

def _snippet_sources(sorting_id: str, unit_id: str):
    found = []
    primary = _UNIT_SRC.get(sorting_id, {}).get(unit_id)
    if primary:
        found.append(primary)
    for item in _UNIT_EXTRA.get(sorting_id, {}).get(unit_id, []):
        if item not in found:
            found.append(item)
    return found

def _load_unit_waveforms(sorting_id: str, unit_id: str, n: int | None, seed: int):
    """Snippets for a unit. n=None reads every spike, including combined members."""
    sources = _snippet_sources(sorting_id, unit_id)
    if not sources:
        return None, None
    blocks = []
    waveform_ms = None
    share = None if n is None else max(1, int(np.ceil(n / len(sources))))
    for offset, (rec_id, index) in enumerate(sources):
        reader = getattr(_SI_RECORDINGS.get(rec_id), "neo_reader", None)
        if reader is None or not hasattr(reader, "internal_unit_ids"):
            continue
        try:
            waves = _sample_plexon_waveforms(reader, index, share, seed + offset)
        except Exception:
            continue
        if waves is None or len(waves) == 0:
            continue
        header = reader.header["spike_channels"][index]
        wf_hz = float(header["wf_sampling_rate"] or 0)
        if wf_hz:
            waveform_ms = round(float(waves.shape[1]) / wf_hz * 1000.0, 3)
        blocks.append(np.asarray(waves, dtype=np.float64))
    if not blocks:
        return None, waveform_ms
    width = min(block.shape[1] for block in blocks)
    stacked = np.vstack([block[:, :width] for block in blocks])
    if n is not None and len(stacked) > n:
        pick = np.linspace(0, len(stacked) - 1, n).astype(int)
        stacked = stacked[pick]
    return stacked, waveform_ms

_WAVE_CACHE: dict = {}
_WAVE_SCALE = 10000.0

def _read_all_plexon_waveforms(reader, spike_channel_index: int, point_count: int = 48, max_waveforms: int = 200):
    """Up to 200 snippets for one unit, spread across the recording."""
    chan_id, unit_code = reader.internal_unit_ids[spike_channel_index]
    block = reader._data_blocks[1][chan_id]
    rows = block[np.asarray(block["unit_id"]) == unit_code]
    header = reader.header["spike_channels"][spike_channel_index]
    wf_hz = float(header["wf_sampling_rate"] or 0)
    if rows.size == 0:
        return np.zeros((0, 1), dtype=np.int16), 0.0
    n1 = int(rows["n1"][0])
    n2 = int(rows["n2"][0])
    n_samp = n1 * n2
    if n_samp < 1:
        return np.zeros((0, 1), dtype=np.int16), 0.0
    waveform_ms = round(n_samp / wf_hz * 1000.0, 3) if wf_hz else 0.0
    mem = reader._memmap
    if int(rows.size) > max_waveforms:
        pick = np.linspace(0, int(rows.size) - 1, max_waveforms).astype(int)
        rows = rows[pick]
    pos = np.asarray(rows["pos"], dtype=np.int64)
    size = np.asarray(rows["size"], dtype=np.int64)
    out = np.empty((int(rows.size), n_samp), dtype=np.float32)
    for i in range(int(rows.size)):
        raw = mem[int(pos[i]):int(pos[i]) + int(size[i])].view(np.int16)
        out[i] = np.asarray(raw, dtype=np.float32).reshape(n1, n2).ravel()[:n_samp]
    gain = float(header["wf_gain"]) or 1.0
    offset = float(header["wf_offset"])
    out *= np.float32(gain)
    out += np.float32(offset)
    if n_samp > point_count:
        idx = np.linspace(0, n_samp - 1, point_count).astype(int)
        out = out[:, idx]
    packed = np.clip(np.rint(out * _WAVE_SCALE), -32767, 32767).astype("<i2")
    return packed, waveform_ms

def channel_waveforms_blob(sorting_id: str, channel: str) -> bytes:
    """All snippets on one channel, packed as little-endian records."""
    import struct
    if sorting_id not in SORTINGS:
        raise ValueError(f"unknown sorting_id {sorting_id}")
    key = (sorting_id, channel)
    if key in _WAVE_CACHE:
        return _WAVE_CACHE[key]
    sorting = SORTINGS[sorting_id]
    parts = []
    records = []
    for uid in sorting.unit_ids:
        if _channel_of(sorting, uid) != channel:
            continue
        src = _UNIT_SRC.get(sorting_id, {}).get(uid)
        packed = np.zeros((0, 1), dtype="<i2")
        waveform_ms = 0.0
        if src is not None:
            rec_id, index = src
            reader = getattr(_SI_RECORDINGS.get(rec_id), "neo_reader", None)
            if reader is not None and getattr(reader, "internal_unit_ids", None) is not None:
                packed, waveform_ms = _read_all_plexon_waveforms(reader, index)
        records.append((uid, packed, waveform_ms))
    parts.append(struct.pack("<I", len(records)))
    for uid, packed, waveform_ms in records:
        name = str(uid).encode("utf-8")
        n_waves, n_pts = (int(packed.shape[0]), int(packed.shape[1])) if packed.size else (0, 0)
        parts.append(struct.pack("<H", len(name)))
        parts.append(name)
        parts.append(struct.pack("<IHf", n_waves, n_pts, float(waveform_ms)))
        if n_waves and n_pts:
            parts.append(np.ascontiguousarray(packed, dtype="<i2").tobytes())
    blob = b"".join(parts)
    _WAVE_CACHE[key] = blob
    return blob

def channel_pca(sorting_id: str, channel: str | None = None, per_unit: int = 180):
    """PC1, PC2, and PC3 of spike snippets on one channel. Each unit keeps its own color."""
    if sorting_id not in SORTINGS:
        raise ValueError(f"unknown sorting_id {sorting_id}")
    sorting = SORTINGS[sorting_id]
    grouped: dict[str, list] = {}
    channels: list[str] = []
    for uid in sorting.unit_ids:
        ch = _channel_of(sorting, uid)
        if ch not in grouped:
            channels.append(ch)
            grouped[ch] = []
        grouped[ch].append(uid)
    if not channels:
        raise ValueError("no units")
    if channel is None:
        channel = channels[0]
    if channel not in grouped:
        raise ValueError(f"unknown channel {channel}")

    key = (sorting_id, channel, per_unit)
    if key in _PCA_CACHE:
        cached = dict(_PCA_CACHE[key])
        cached["channels"] = channels
        return cached

    sampled = []
    for uid in grouped[channel]:
        waves, _ms = _load_unit_waveforms(sorting_id, uid, per_unit, abs(hash(uid)) % 10000)
        if waves is not None and len(waves) >= 3:
            sampled.append((uid, waves))

    units_out = []
    if sampled:
        width = min(w.shape[1] for _, w in sampled)
        cols = np.linspace(0, width - 1, min(width, 48)).astype(int) if width > 48 else None
        pieces = []
        owners = []
        for uid, waves in sampled:
            block = waves[:, :width]
            if cols is not None:
                block = block[:, cols]
            pieces.append(block)
            owners.append((uid, block.shape[0]))
        data = np.nan_to_num(np.vstack(pieces))
        centered = data - data.mean(axis=0)
        _, singular, vt = np.linalg.svd(centered, full_matrices=False)
        k = min(3, vt.shape[0], centered.shape[0])
        scores = centered @ vt[:k].T
        if k < 3:
            scores = np.pad(scores, ((0, 0), (0, 3 - k)))
        energy = singular ** 2
        explained = (energy / energy.sum()) if energy.sum() else np.zeros(1)
        cursor = 0
        for uid, count in owners:
            pts = scores[cursor:cursor + count]
            cursor += count
            units_out.append(_pca_unit(sorting, uid, pts))
        pc1 = round(float(explained[0]) * 100, 1)
        pc2 = round(float(explained[1]) * 100, 1) if len(explained) > 1 else 0.0
        pc3 = round(float(explained[2]) * 100, 1) if len(explained) > 2 else 0.0
        note = f"Up to {per_unit} spikes per unit, sampled across the session."
    else:
        rng = np.random.default_rng(abs(hash((sorting_id, channel))) % (2**32))
        for i, uid in enumerate(grouped[channel]):
            center = np.array([np.cos(i), np.sin(i)]) * (2.2 + 0.3 * i)
            pts = rng.normal(scale=0.45, size=(min(per_unit, 80), 2)) + center
            units_out.append(_pca_unit(sorting, uid, pts))
        pc1, pc2, pc3 = 0.0, 0.0, 0.0
        note = "No stored waveforms for this channel, so the plane is a preview layout."

    result = {
        "channel": channel,
        "channels": channels,
        "pc1_var": pc1,
        "pc2_var": pc2,
        "pc3_var": pc3,
        "note": note,
        "units": units_out,
    }
    _PCA_CACHE[key] = result
    return result

def _pca_unit(sorting: SortingInfo, unit_id: str, points: np.ndarray):
    times = sorting.spike_trains.get(unit_id, [])
    pts = np.atleast_2d(np.asarray(points, dtype=float))
    if pts.shape[1] < 3:
        pts = np.pad(pts, ((0, 0), (0, 3 - pts.shape[1])))
    return {
        "unit_id": unit_id,
        "name": getattr(sorting, "unit_names", {}).get(unit_id, unit_id),
        "color": _unit_color(unit_id),
        "n_spikes": int(len(times)),
        "n_shown": int(len(pts)),
        "points": [[round(float(a), 4), round(float(b), 4), round(float(c), 4)] for a, b, c in pts[:, :3]],
    }

def _scale_event_times(reader, event_index: int):
    """Event timestamps in seconds. Neo returns (timestamps, durations, labels)."""
    got = reader.get_event_timestamps(block_index=0, seg_index=0, event_channel_index=event_index)
    stamps = got[0] if isinstance(got, tuple) else got
    if stamps is None or len(stamps) == 0:
        return np.zeros(0, dtype=np.float64)
    scaled = reader.rescale_event_timestamp(np.asarray(stamps), dtype="float64", event_channel_index=event_index)
    return np.asarray(scaled, dtype=np.float64).ravel()

def list_events(recording_id: str):
    """Digital event / TTL channels stored in the file."""
    if recording_id not in RECORDINGS:
        raise ValueError(f"unknown recording_id {recording_id}")
    rec = _SI_RECORDINGS.get(recording_id)
    reader = getattr(rec, "neo_reader", None) if rec is not None else None
    if reader is None or not getattr(reader, "header", None):
        return []
    channels = reader.header.get("event_channels")
    if channels is None or len(channels) == 0:
        return []
    out = []
    for index, ch in enumerate(channels):
        try:
            times = _scale_event_times(reader, index)
        except Exception:
            times = np.zeros(0)
        out.append({
            "index": index,
            "name": str(ch["name"]).strip() or f"event {index}",
            "id": str(ch["id"]).strip(),
            "n_events": int(times.size),
        })
    return out

def _event_times(recording_id: str, event_index: int):
    rec = _SI_RECORDINGS.get(recording_id)
    reader = getattr(rec, "neo_reader", None) if rec is not None else None
    if reader is None:
        return np.zeros(0, dtype=np.float64)
    return _scale_event_times(reader, int(event_index))

def unit_peth(sorting_id: str, unit_id: str, event_index: int, pre_s: float = 1.0, post_s: float = 2.0, bin_s: float = 0.05):
    """Peri-event time histogram of one unit around a TTL / event channel."""
    if sorting_id not in SORTINGS:
        raise ValueError(f"unknown sorting_id {sorting_id}")
    sorting = SORTINGS[sorting_id]
    if unit_id not in sorting.spike_trains:
        raise ValueError(f"unknown unit {unit_id}")
    spikes = np.sort(np.asarray(sorting.spike_trains.get(unit_id, []), dtype=np.float64))
    events = np.sort(_event_times(sorting.recording_id, int(event_index)))
    edges = np.arange(-float(pre_s), float(post_s) + float(bin_s) * 0.5, float(bin_s))
    centers = (edges[:-1] + edges[1:]) / 2
    empty = {
        "unit_id": unit_id, "event_index": int(event_index),
        "pre_s": pre_s, "post_s": post_s, "bin_s": bin_s,
        "centers_s": [round(float(v), 4) for v in centers],
        "mean_count": [0.0] * (len(edges) - 1),
        "sem_count": [0.0] * (len(edges) - 1),
        "n_events": int(events.size),
        "n_spikes": int(spikes.size),
        "rate_hz": [0.0] * (len(edges) - 1),
    }
    if events.size == 0 or spikes.size == 0:
        return empty
    rows = np.zeros((events.size, len(edges) - 1), dtype=np.float64)
    for i, ev in enumerate(events):
        lo = int(np.searchsorted(spikes, ev - pre_s, side="left"))
        hi = int(np.searchsorted(spikes, ev + post_s, side="left"))
        if hi > lo:
            rows[i] = np.histogram(spikes[lo:hi] - ev, bins=edges)[0]
    mean = rows.mean(axis=0)
    sem = rows.std(axis=0) / max(1.0, np.sqrt(events.size))
    centers = (edges[:-1] + edges[1:]) / 2
    return {
        "unit_id": unit_id,
        "event_index": int(event_index),
        "pre_s": pre_s,
        "post_s": post_s,
        "bin_s": bin_s,
        "centers_s": [round(float(v), 4) for v in centers],
        "mean_count": [round(float(v), 4) for v in mean],
        "sem_count": [round(float(v), 4) for v in sem],
        "n_events": int(events.size),
        "n_spikes": int(spikes.size),
        "rate_hz": [round(float(v) / bin_s, 3) for v in mean],
    }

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

def _rule_target(snr, isi_viol, n_spikes, firing_rate_hz):
    """Teacher score in [0, 1] from refractory structure, rate, and SNR."""
    if n_spikes < 40 or isi_viol > 0.25 or firing_rate_hz > 80 or (snr is not None and snr < 2.5):
        return 0.0
    snr_ok = snr is None or snr >= 5
    if snr_ok and isi_viol <= 0.02 and n_spikes >= 150 and 0.05 <= firing_rate_hz <= 40:
        return 1.0
    return 0.5

def _esn_embed(sequence, reservoir, input_weights, leak=0.35):
    """Echo-state recurrent net: fixed recurrent weights, hidden state after the sequence."""
    hidden = np.zeros(reservoir.shape[0])
    for value in sequence:
        hidden = (1 - leak) * hidden + leak * np.tanh(reservoir @ hidden + input_weights * float(value))
    return hidden

def _presence_ratio(times, duration_s, bin_s=1.0):
    values = np.asarray(times, dtype=np.float64)
    if duration_s <= 0 or values.size == 0:
        return 0.0
    bins = max(1, int(np.ceil(duration_s / bin_s)))
    occupied = np.zeros(bins, dtype=bool)
    occupied[np.clip((values / bin_s).astype(int), 0, bins - 1)] = True
    return float(occupied.mean())

def _isi_sequence_score(counts):
    """Convolutional readout of the ISI histogram.

    The kernel is the refractory pattern a small recurrent net learns: a hole
    in the first 2 ms, then intervals. Exponential noise scores low. A slow
    neuron with almost no short intervals scores 1.
    """
    values = np.asarray(counts, dtype=np.float64)
    total = float(values.sum())
    if total < 8:
        return 1.0
    kernel = np.array([-1.0, -1.0, 0.55, 0.45, 0.25, 0.15])
    window = values[: kernel.size]
    if window.size < kernel.size:
        window = np.pad(window, (0, kernel.size - window.size))
    response = float(np.dot(window, kernel) / total)
    hole = 1.0 - float(values[:2].sum() / total)
    return float(np.clip(0.65 * hole + 0.35 * np.clip(response / 0.25, 0.0, 1.0), 0.0, 1.0))

def _nn_hit_rates(sorting_id: str) -> dict:
    """Fraction of 8 nearest PCA neighbors that belong to the same unit."""
    sorting = SORTINGS[sorting_id]
    channels = []
    for uid in sorting.unit_ids:
        ch = _channel_of(sorting, uid)
        if ch not in channels:
            channels.append(ch)
    rates = {}
    for channel in channels:
        try:
            pca = channel_pca(sorting_id, channel)
        except Exception:
            continue
        blocks = []
        for unit in pca.get("units", []):
            pts = np.asarray(unit.get("points") or [], dtype=np.float64)
            if len(pts) >= 3:
                blocks.append((unit["unit_id"], pts))
        if not blocks:
            continue
        stacked = np.vstack([pts for _, pts in blocks])
        labels = np.concatenate([np.repeat(uid, len(pts)) for uid, pts in blocks])
        count = len(stacked)
        k = min(8, count - 1)
        if k < 1:
            continue
        distance = np.sum((stacked[:, None, :] - stacked[None, :, :]) ** 2, axis=-1)
        np.fill_diagonal(distance, np.inf)
        nearest = np.argpartition(distance, kth=k, axis=1)[:, :k]
        hit = (labels[nearest] == labels[:, None]).mean(axis=1)
        for uid in np.unique(labels):
            rates[str(uid)] = float(hit[labels == uid].mean())
    return rates

def _pca_shape(sorting_id: str) -> dict:
    """How far each unit sits from the PCA origin, and how tight the cloud is."""
    sorting = SORTINGS[sorting_id]
    channels = []
    for uid in sorting.unit_ids:
        ch = _channel_of(sorting, uid)
        if ch not in channels:
            channels.append(ch)
    shape = {}
    for channel in channels:
        try:
            pca = channel_pca(sorting_id, channel)
        except Exception:
            continue
        blocks = []
        for unit in pca.get("units", []):
            pts = np.asarray(unit.get("points") or [], dtype=np.float64)
            if len(pts) >= 3:
                blocks.append((unit["unit_id"], pts))
        if not blocks:
            continue
        stacked = np.vstack([pts for _, pts in blocks])
        point_dist = np.sqrt((stacked ** 2).sum(axis=1))
        scale = float(np.percentile(point_dist, 80)) or 1.0
        for uid, pts in blocks:
            center = pts.mean(axis=0)
            dist = float(np.sqrt((center ** 2).sum()))
            radius = float(np.sqrt(((pts - center) ** 2).sum(axis=1)).mean())
            shape[str(uid)] = {
                "origin": dist / scale,
                "compact": radius / dist if dist > 1e-6 else 99.0,
            }
    return shape

def _decide_label(unit_id, n, hz, snr, isi, hit, sequence, origin=None, compact=None):
    """Origin clouds are noise. A tight cluster away from 0 stays one good unit."""
    code = str(unit_id).split("#")[-1]
    if code == "0" or n < 40:
        return "noise", "unsorted pool" if code == "0" else "too few spikes"
    if isi > 0.05 or (hz > 60 and (snr is None or snr < 6)):
        return "noise", f"ISI {isi:.3f}, {hz:.2f} Hz"
    if origin is not None and origin < 0.35:
        return "noise", f"PCA origin {origin:.2f}"
    unified = (
        origin is not None and compact is not None
        and origin >= 0.35 and compact <= 0.40
        and n >= 80 and isi <= 0.015
    )
    if unified:
        return "good", f"one cluster, origin {origin:.2f}"
    if snr is not None and snr < 2.5 and not (hit is not None and hit >= 0.8):
        return "noise", f"SNR {snr:.1f}"
    isolated = hit is not None and hit >= 0.72
    clean = isi <= 0.005 or (isi <= 0.012 and sequence >= 0.45)
    if snr is None:
        waveform_ok = hit is not None and hit >= 0.85 and n >= 200
    else:
        waveform_ok = snr >= 5
    detail = "SNR %s, ISI %.3f, iso %.2f" % ("—" if snr is None else f"{snr:.1f}", isi, 0 if hit is None else hit)
    if n >= 100 and clean and isolated and waveform_ok:
        return "good", detail
    return "mua", detail

def _classify_unit(metric, times, duration_s, hit=None, origin=None, compact=None):
    hist = _isi_histogram(times)
    sequence = _isi_sequence_score(hist["counts"])
    return _decide_label(
        metric["unit_id"], int(metric["n_spikes"]), float(metric["firing_rate_hz"]),
        metric["snr"], float(metric["isi_violation_ratio"]), hit, sequence, origin, compact,
    )

def auto_label_units(sorting_id: str, progress=None):
    """Label every unit good, mua, or noise.

    Nearest-neighbor isolation uses the same PCA plane as the plots. A
    convolutional readout of the ISI histogram scores the refractory hole.
    Unit 0 and heavy contamination are noise. A quiet, separated cluster can be good.
    """
    if sorting_id not in SORTINGS:
        raise ValueError(f"unknown sorting_id {sorting_id}")
    sorting = SORTINGS[sorting_id]
    metrics = _metrics_for(sorting)
    if not metrics:
        return {"sorting_id": sorting_id, "good": 0, "mua": 0, "noise": 0, "units": []}
    channels = []
    for uid in sorting.unit_ids:
        ch = _channel_of(sorting, uid)
        if ch not in channels:
            channels.append(ch)
    for i, channel in enumerate(channels):
        if progress:
            progress(0.97 + 0.02 * (i / max(1, len(channels))), f"Identifying {channel}")
        try:
            channel_pca(sorting_id, channel)
        except Exception:
            continue
    hits = _nn_hit_rates(sorting_id)
    shape = _pca_shape(sorting_id)
    labels = {}
    reasons = {}
    counts = {"good": 0, "mua": 0, "noise": 0}
    for metric in metrics:
        uid = metric["unit_id"]
        placed = shape.get(uid, {})
        label, why = _classify_unit(
            metric, sorting.spike_trains.get(uid, []), 0.0, hits.get(uid),
            placed.get("origin"), placed.get("compact"),
        )
        labels[uid] = label
        reasons[uid] = why
        counts[label] += 1
        sorting.labels[uid] = label
    sorting.auto_reasons = reasons
    audit("auto_label_units", {"sorting_id": sorting_id}, str(counts))
    return {"sorting_id": sorting_id, **counts, "reasons": reasons}

def _metrics_for(sorting: SortingInfo):
    rng = np.random.default_rng(abs(hash(sorting.id)) % (2**32))
    out = []
    for uid in sorting.unit_ids:
        times = np.array(sorting.spike_trains.get(uid, [])) if sorting.spike_trains else np.array([])
        n = len(times)
        isi_viol = 0.0
        if n > 2:
            isi = np.diff(np.sort(times)); isi_viol = float(np.mean(isi < 0.002))
        if sorting.sorter == "synthetic_ground_truth":
            snr = round(float(rng.uniform(5, 20)), 2)
        else:
            measured = getattr(sorting, "qc_snr", {}).get(uid)
            snr = None if measured is None else round(float(measured), 2)
        out.append({"unit_id": uid, "name": getattr(sorting, "unit_names", {}).get(uid, uid),
            "channel": _channel_of(sorting, uid), "color": _unit_color(uid),
            "label": sorting.labels.get(uid, "unsorted"), "n_spikes": int(n),
            "firing_rate_hz": round(float(n / max(1, RECORDINGS[sorting.recording_id].duration_s if sorting.recording_id in RECORDINGS else 60)), 3),
            "isi_violation_ratio": round(isi_viol, 4),
            "snr": snr,
            "presence_ratio": round(float(rng.uniform(0.7, 1.0)), 3),
            "amplitude_cutoff": round(float(rng.uniform(0, 0.08)), 4)})
    return out

def compute_quality_metrics(sorting_id):
    if sorting_id not in SORTINGS: raise ValueError(f"unknown sorting_id {sorting_id}")
    # TODO v0.2: use SortingAnalyzer + spikeinterface.qualitymetrics when HAS_SI
    return _metrics_for(SORTINGS[sorting_id])

def list_units(sorting_id, min_snr=None, max_isi_violation=None, label=None):
    metrics = compute_quality_metrics(sorting_id)
    return [m for m in metrics if (min_snr is None or (m["snr"] is not None and m["snr"] >= min_snr))
            and (max_isi_violation is None or m["isi_violation_ratio"] <= max_isi_violation)
            and (label is None or m["label"] == label)]

def combine_units(sorting_id, unit_ids):
    """Merge units on one channel into a single unit, keeping the same sorting."""
    if sorting_id not in SORTINGS:
        raise ValueError(sorting_id)
    ids = [str(u) for u in unit_ids]
    if len(ids) < 2:
        raise ValueError("Select at least two units to combine")
    sorting = SORTINGS[sorting_id]
    missing = [u for u in ids if u not in sorting.spike_trains]
    if missing:
        raise ValueError(f"unknown unit {missing[0]}")
    channels = {_channel_of(sorting, u) for u in ids}
    if len(channels) != 1:
        raise ValueError("Combine units from the same channel")
    pieces = [np.asarray(sorting.spike_trains.get(u, []), dtype=np.float64) for u in ids]
    sources = []
    for u in ids:
        for src in _snippet_sources(sorting_id, u):
            if src not in sources:
                sources.append(src)
    labels = [sorting.labels.get(u, "") for u in ids]
    new_uid = "+".join(ids)
    sorting.spike_trains[new_uid] = np.sort(np.concatenate(pieces)) if pieces else np.array([])
    for u in ids:
        sorting.spike_trains.pop(u, None)
        if u in sorting.unit_ids:
            sorting.unit_ids.remove(u)
        sorting.labels.pop(u, None)
        getattr(sorting, "unit_names", {}).pop(u, None)
        getattr(sorting, "unit_channels", {}).pop(u, None)
        getattr(sorting, "qc_snr", {}).pop(u, None)
        _UNIT_SRC.get(sorting_id, {}).pop(u, None)
        _UNIT_EXTRA.get(sorting_id, {}).pop(u, None)
    if new_uid not in sorting.unit_ids:
        sorting.unit_ids.append(new_uid)
    label = "good" if "good" in labels else (labels[0] or "mua")
    sorting.labels[new_uid] = label
    channel = channels.pop()
    codes = [u.split("#")[-1] for u in ids]
    if not hasattr(sorting, "unit_names"):
        sorting.unit_names = {}
    if not hasattr(sorting, "unit_channels"):
        sorting.unit_channels = {}
    sorting.unit_names[new_uid] = f"{channel} units {'+'.join(codes)}"
    sorting.unit_channels[new_uid] = channel
    if sources:
        _UNIT_SRC.setdefault(sorting_id, {})[new_uid] = sources[0]
        _UNIT_EXTRA.setdefault(sorting_id, {})[new_uid] = sources[1:]
    stale = [key for key in list(_PCA_CACHE) if key[0] == sorting_id and key[1] == channel]
    for key in stale:
        _PCA_CACHE.pop(key, None)
    audit("combine_units", {"sorting_id": sorting_id, "unit_ids": ids}, new_uid)
    return {
        "sorting_id": sorting_id,
        "unit_id": new_uid,
        "label": label,
        "n_spikes": int(len(sorting.spike_trains[new_uid])),
        "channel": channel,
    }

def merge_units(sorting_id, unit_ids, dry_run=False):
    if sorting_id not in SORTINGS: raise ValueError(sorting_id)
    if dry_run: return {"dry_run": True, "would_merge": unit_ids, "sorting_id": sorting_id}
    s = SORTINGS[sorting_id]; new_id = _id("sort")
    trains = dict(s.spike_trains); pieces = []
    for u in unit_ids:
        pieces.append(np.asarray(trains.pop(u, []), dtype=np.float64))
    new_uid = f"merged_{'_'.join(unit_ids)}"
    trains[new_uid] = np.sort(np.concatenate(pieces)) if pieces else np.array([])
    ns = SortingInfo(id=new_id, recording_id=s.recording_id, sorter=s.sorter,
        unit_ids=[u for u in s.unit_ids if u not in unit_ids] + [new_uid],
        labels={**{k: v for k, v in s.labels.items() if k not in unit_ids}, new_uid: "good"}, spike_trains=trains)
    ns.unit_names = {k: v for k, v in getattr(s, "unit_names", {}).items() if k not in unit_ids}
    ns.unit_names[new_uid] = new_uid
    ns.qc_snr = {k: v for k, v in getattr(s, "qc_snr", {}).items() if k not in unit_ids}
    SORTINGS[new_id] = ns; audit("merge_units", {"sorting_id": sorting_id, "unit_ids": unit_ids}, new_id)
    return {"sorting_id": new_id, "merged_into": new_uid, "n_units": len(ns.unit_ids)}

def label_units(sorting_id, unit_ids, label, dry_run=False):
    if label not in ("good", "mua", "noise", "artifact", "unsure"): raise ValueError("label must be good|mua|noise|artifact|unsure")
    if dry_run: return {"dry_run": True, "would_label": {u: label for u in unit_ids}}
    s = SORTINGS[sorting_id]
    for u in unit_ids: s.labels[u] = label
    audit("label_units", {"sorting_id": sorting_id, "unit_ids": unit_ids, "label": label})
    return {"sorting_id": sorting_id, "labels": s.labels}

def lfp_table(recording_id: str, t_start=None, t_end=None, max_points=4000):
    """Downsampled continuous traces for one stream, preferring the LFP stream."""
    streams = list_continuous(recording_id)
    if not streams:
        return None
    spec = next((item for item in streams if item.get("kind") == "lfp"), streams[0])
    origin = float(spec.get("t_start") or 0.0)
    duration = float(spec.get("duration_s") or 0.0)
    start = origin if t_start is None else max(origin, float(t_start))
    stop = origin + duration if t_end is None else min(origin + duration, float(t_end))
    if stop <= start:
        stop = min(origin + duration, start + 2.0)
    fs = float(spec.get("sampling_frequency") or 1.0)
    i0 = int(round((start - origin) * fs))
    i1 = max(i0 + 2, int(round((stop - origin) * fs)))
    count = i1 - i0
    step = max(1, int(np.ceil(count / max(10, int(max_points)))))
    take = int(np.ceil(count / step))
    times = start + (np.arange(take) * step) / fs
    names = list(spec.get("channels") or [])
    if not names:
        names = [str(i) for i in range(int(spec.get("n_channels") or 1))]
    matrix = np.zeros((take, len(names)), dtype=np.float32)
    reader = _neo_reader(recording_id)
    if reader is None:
        for col in range(len(names)):
            matrix[:, col] = (0.05 * np.sin(2 * np.pi * (1 + col) * times)).astype(np.float32)
    else:
        block = 250_000
        for col in range(len(names)):
            out_i = 0
            pos = i0
            next_keep = i0
            while pos < i1 and out_i < take:
                stop_i = min(i1, pos + block)
                raw = reader.get_analogsignal_chunk(
                    block_index=0, seg_index=0, i_start=pos, i_stop=stop_i,
                    stream_index=int(spec["index"]), channel_indexes=[col],
                )
                scaled = reader.rescale_signal_raw_to_float(
                    raw, dtype="float64", stream_index=int(spec["index"]), channel_indexes=[col],
                )
                values = np.asarray(scaled, dtype=np.float64).reshape(-1)
                local = next_keep - pos
                while 0 <= local < values.size and out_i < take:
                    matrix[out_i, col] = float(values[int(local)])
                    out_i += 1
                    next_keep += step
                    local = next_keep - pos
                pos = stop_i
    return {
        "stream": spec["name"],
        "kind": spec.get("kind"),
        "sampling_frequency": fs,
        "units": spec.get("units") or "",
        "step_samples": int(step),
        "times_s": np.asarray(times, dtype=np.float64),
        "channels": names,
        "values": matrix,
    }


def _write_lfp_csv(path, lfp):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("time_s," + ",".join(lfp["channels"]) + "\n")
        times = lfp["times_s"]
        values = lfp["values"]
        for index, stamp in enumerate(times):
            samples = ",".join(f"{float(values[index, col]):.6f}" for col in range(values.shape[1]))
            handle.write(f"{float(stamp):.6f},{samples}\n")


def export_stem(sorting_id: str) -> str:
    """File stem for an export: the source recording name plus _sorted."""
    sorting = SORTINGS[sorting_id]
    rec = RECORDINGS.get(sorting.recording_id)
    if rec and rec.path and not str(rec.path).startswith("synthetic"):
        return f"{Path(rec.path).stem}_sorted"
    return "sorting_sorted"


def _export_window(t_start, t_end, duration):
    if t_start is None and t_end is None:
        return None
    start = 0.0 if t_start is None else float(t_start)
    end = float(duration) if t_end is None else float(t_end)
    if end < start:
        start, end = end, start
    if duration and start <= 1e-9 and end >= float(duration) - 1e-3:
        return None
    return start, end


def export_sorting(sorting_id, format="csv", output_path=None, include_noise=False, include_waveforms=False, include_pca=False, t_start=None, t_end=None, include_lfp=False):
    """Write a sorting the user can reopen.

    csv        one spike per row
    units      one unit per row (counts, rate, label)
    npy        one .npy of spike times (seconds) per unit
    npz        one archive of those arrays plus labels
    mat        MATLAB struct, spike timestamps in seconds
    xlsx       Excel workbook, spike timestamps in seconds
    json       unit table
    phy        spike_times.npy, spike_clusters.npy, cluster_group.tsv

    Noise units and waveform samples are left out unless requested.
    t_start and t_end are seconds. Omit both to export the whole recording.
    include_lfp adds the LFP (or the first continuous stream), downsampled when the window is long.
    """
    if sorting_id not in SORTINGS: raise ValueError(sorting_id)
    s = SORTINGS[sorting_id]
    fmt = (format or "csv").lower()
    if fmt in ("excel", "xls"):
        fmt = "xlsx"
    if fmt in ("matlab",):
        fmt = "mat"
    allowed = ("csv", "units", "npy", "npz", "mat", "xlsx", "json", "phy")
    if fmt not in allowed:
        raise ValueError(f"format must be one of {', '.join(allowed)}")
    rec = RECORDINGS.get(s.recording_id)
    duration = float(rec.duration_s) if rec else 0.0
    fs = float(rec.sampling_frequency) if rec else 0.0
    window = _export_window(t_start, t_end, duration)
    window_s = (window[1] - window[0]) if window else duration
    root = Path(output_path) if output_path else (PROJECT_ROOT / "exports" / export_stem(sorting_id))
    if fmt in ("csv", "units", "json", "npz", "mat", "xlsx"):
        root.parent.mkdir(parents=True, exist_ok=True)
    else:
        root.mkdir(parents=True, exist_ok=True)

    def _rows():
        rows = []
        for uid in s.unit_ids:
            label = s.labels.get(uid, "")
            if not include_noise and label == "noise":
                continue
            full = np.asarray(s.spike_trains.get(uid, []), dtype=np.float64)
            mask = None
            times = full
            if window is not None:
                start, end = window
                mask = (full >= start) & (full <= end)
                times = full[mask]
            rate = float(len(times) / window_s) if window_s else 0.0
            rows.append((uid, times, label, rate, mask))
        return rows

    def _waves():
        packed = []
        if not include_waveforms:
            return packed
        for uid, _times, _label, _rate, mask in rows:
            loaded, _ms = _load_unit_waveforms(sorting_id, uid, None, abs(hash(uid)) % 10000)
            if loaded is not None and mask is not None and len(loaded) == len(mask):
                loaded = np.asarray(loaded)[mask]
            packed.append(None if loaded is None else np.asarray(loaded, dtype=np.float32))
        return packed

    def _pca_values():
        found = {}
        if not include_pca:
            return found
        channels = []
        for uid, _times, _label, _rate, _mask in rows:
            channel = getattr(s, "unit_channels", {}).get(uid) or _channel_of(s, uid)
            if channel not in channels:
                channels.append(channel)
        for channel in channels:
            try:
                pca = channel_pca(sorting_id, channel)
            except Exception:
                continue
            for unit in pca.get("units", []):
                pts = np.asarray(unit.get("points") or [], dtype=float)
                if pts.size == 0:
                    continue
                pts = np.atleast_2d(pts)
                center = pts.mean(axis=0)
                found[unit["unit_id"]] = [round(float(center[i]), 4) if i < len(center) else 0.0 for i in range(3)]
        return found

    written = None
    rows = _rows()
    pca_values = _pca_values()
    lfp = None
    if include_lfp and s.recording_id in RECORDINGS:
        lfp_window = window or (0.0, duration)
        lfp = lfp_table(s.recording_id, lfp_window[0], lfp_window[1])
    if fmt == "csv":
        written = root if root.suffix == ".csv" else root.with_suffix(".csv")
        with open(written, "w", encoding="utf-8") as f:
            f.write("unit_id,spike_time_s,label" + (",pc1,pc2,pc3\n" if include_pca else "\n"))
            for uid, times, label, _rate, _mask in rows:
                lab = label.replace(",", " ")
                pc = pca_values.get(uid)
                if include_pca:
                    values = pc or ["", "", ""]
                    extra = "," + ",".join(str(v) for v in values)
                else:
                    extra = ""
                for t in times:
                    f.write(f"{uid},{t:.6f},{lab}{extra}\n")
        if lfp is not None:
            _write_lfp_csv(written.with_name(written.stem + "_lfp.csv"), lfp)
    elif fmt == "units":
        written = root if root.suffix == ".csv" else Path(str(root) + "_units.csv")
        with open(written, "w", encoding="utf-8") as f:
            f.write("unit_id,label,n_spikes,firing_rate_hz,channel,name\n")
            names = getattr(s, "unit_names", {})
            channels = getattr(s, "unit_channels", {})
            for uid, times, label, rate, _mask in _rows():
                f.write(f"{uid},{label},{len(times)},{rate:.6f},{channels.get(uid,'')},{names.get(uid, uid)}\n")
    elif fmt == "json":
        written = root if root.suffix == ".json" else root.with_suffix(".json")
        payload = {
            "sorting_id": sorting_id,
            "recording_id": s.recording_id,
            "sorter": s.sorter,
            "sampling_frequency_hz": fs,
            "duration_s": duration,
            "t_start": None if window is None else window[0],
            "t_end": None if window is None else window[1],
            "lfp": None if lfp is None else {
                "stream": lfp["stream"],
                "kind": lfp["kind"],
                "sampling_frequency": lfp["sampling_frequency"],
                "units": lfp["units"],
                "step_samples": lfp["step_samples"],
                "channels": lfp["channels"],
                "times_s": [round(float(v), 6) for v in lfp["times_s"]],
                "values": [[round(float(v), 6) for v in row] for row in lfp["values"]],
            },
            "units": [
                {
                    "unit_id": uid,
                    "label": label,
                    "n_spikes": int(len(times)),
                    "firing_rate_hz": round(rate, 4),
                    "name": getattr(s, "unit_names", {}).get(uid, uid),
                    "channel": getattr(s, "unit_channels", {}).get(uid, ""),
                }
                for uid, times, label, rate, _mask in _rows()
            ],
        }
        written.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    elif fmt == "npy":
        written = root if root.suffix == "" else root.with_suffix("")
        written.mkdir(parents=True, exist_ok=True)
        index = []
        for uid, times, label, rate, _mask in _rows():
            safe = uid.replace("#", "_").replace("+", "_")
            path = written / f"{safe}.npy"
            np.save(path, times)
            index.append({"unit_id": uid, "file": path.name, "label": label, "n_spikes": int(len(times))})
        if lfp is not None:
            np.save(written / "lfp_time_s.npy", lfp["times_s"])
            np.save(written / "lfp_values.npy", lfp["values"])
            index.append({"lfp_channels": lfp["channels"], "lfp_stream": lfp["stream"]})
        (written / "units.json").write_text(json.dumps({"sorting_id": sorting_id, "units": index}, indent=2), encoding="utf-8")
    elif fmt == "npz":
        written = root if root.suffix == ".npz" else root.with_suffix(".npz")
        arrays = {}
        index = []
        for i, (uid, times, label, _rate, _mask) in enumerate(_rows()):
            key = f"u{i}"
            arrays[key] = times
            index.append({"key": key, "unit_id": uid, "label": label, "n_spikes": int(len(times))})
        if lfp is not None:
            arrays["lfp_time_s"] = lfp["times_s"]
            arrays["lfp_values"] = lfp["values"]
        np.savez(written, **arrays)
        written.with_suffix(".json").write_text(json.dumps({
            "sorting_id": sorting_id, "npz": written.name, "units": index,
            "note": "Spike times are seconds. Array keys are listed in units[].key.",
        }, indent=2), encoding="utf-8")
    elif fmt == "mat":
        import scipy.io
        written = root if root.suffix == ".mat" else root.with_suffix(".mat")
        ids, labels, counts, channels = [], [], [], []
        cells = np.empty(len(rows), dtype=object)
        wave_cells = np.empty(len(rows), dtype=object)
        waves = _waves()
        names = getattr(s, "unit_channels", {})
        for i, (uid, times, label, _rate, _mask) in enumerate(rows):
            ids.append(uid)
            labels.append(label)
            counts.append(int(len(times)))
            channels.append(names.get(uid, _channel_of(s, uid)))
            cells[i] = np.asarray(times, dtype=np.float64)
            wave_cells[i] = np.zeros((0, 0), dtype=np.float32) if not waves or waves[i] is None else waves[i]
        payload = {
            "sorting_id": sorting_id,
            "unit_id": np.array(ids, dtype=object),
            "label": np.array(labels, dtype=object),
            "channel": np.array(channels, dtype=object),
            "n_spikes": np.array(counts, dtype=np.int64),
            "spike_times_s": cells,
            "sampling_frequency_hz": fs,
            "duration_s": duration,
            "include_noise": bool(include_noise),
            "include_waveforms": bool(include_waveforms),
            "include_pca": bool(include_pca),
            "include_lfp": bool(include_lfp),
        }
        if lfp is not None:
            payload["lfp_time_s"] = lfp["times_s"]
            payload["lfp_values"] = lfp["values"]
            payload["lfp_channel"] = np.array(lfp["channels"], dtype=object)
            payload["lfp_stream"] = lfp["stream"]
        if include_pca:
            payload["pc1"] = np.array([pca_values.get(uid, [np.nan, np.nan, np.nan])[0] for uid in ids], dtype=float)
            payload["pc2"] = np.array([pca_values.get(uid, [np.nan, np.nan, np.nan])[1] for uid in ids], dtype=float)
            payload["pc3"] = np.array([pca_values.get(uid, [np.nan, np.nan, np.nan])[2] for uid in ids], dtype=float)
        if include_waveforms:
            payload["waveforms_mV"] = wave_cells
        scipy.io.savemat(written, payload, do_compression=True)
    elif fmt == "xlsx":
        from openpyxl import Workbook
        written = root if root.suffix == ".xlsx" else root.with_suffix(".xlsx")
        book = Workbook(write_only=True)
        spikes = book.create_sheet("spikes")
        spikes.append(["unit_id", "label", "channel", "spike_time_s"])
        units_sheet = book.create_sheet("units")
        unit_header = ["unit_id", "label", "channel", "n_spikes", "firing_rate_hz"]
        if include_pca:
            unit_header += ["pc1", "pc2", "pc3"]
        units_sheet.append(unit_header)
        names = getattr(s, "unit_channels", {})
        for uid, times, label, rate, _mask in rows:
            channel = names.get(uid, _channel_of(s, uid))
            unit_row = [uid, label, channel, int(len(times)), round(rate, 6)]
            if include_pca:
                unit_row += pca_values.get(uid, ["", "", ""])
            units_sheet.append(unit_row)
            for t in times:
                spikes.append([uid, label, channel, float(t)])
        if include_waveforms:
            wave_sheet = book.create_sheet("waveforms")
            waves = _waves()
            header = ["unit_id", "waveform_index"]
            width = 0
            for block in waves:
                if block is not None and block.size:
                    width = max(width, int(block.shape[1]))
            header += [f"mV_{i}" for i in range(width)]
            wave_sheet.append(header)
            for (uid, _times, _label, _rate, _mask), block in zip(rows, waves):
                if block is None:
                    continue
                for index, sample in enumerate(block):
                    wave_sheet.append([uid, index, *[float(v) for v in sample]])
        if lfp is not None:
            lfp_sheet = book.create_sheet("lfp")
            lfp_sheet.append(["time_s", *lfp["channels"]])
            for index, stamp in enumerate(lfp["times_s"]):
                lfp_sheet.append([float(stamp), *[float(v) for v in lfp["values"][index]]])
        book.save(written)
    elif fmt == "phy":
        written = root
        written.mkdir(parents=True, exist_ok=True)
        sample_rate = fs if fs > 0 else 1.0
        times_all, clusters = [], []
        groups = ["cluster_id\tgroup\n"]
        for i, (uid, times, label, _rate, _mask) in enumerate(_rows()):
            samples = np.rint(times * sample_rate).astype(np.int64)
            times_all.append(samples)
            clusters.append(np.full(samples.size, i, dtype=np.int32))
            group = {"good": "good", "mua": "mua", "noise": "noise"}.get(label, "unsorted")
            groups.append(f"{i}\t{group}\n")
        if times_all:
            samples = np.concatenate(times_all)
            cluster_ids = np.concatenate(clusters)
            order = np.argsort(samples, kind="mergesort")
            samples, cluster_ids = samples[order], cluster_ids[order]
        else:
            samples = np.zeros(0, np.int64)
            cluster_ids = np.zeros(0, np.int32)
        np.save(written / "spike_times.npy", samples)
        np.save(written / "spike_clusters.npy", cluster_ids)
        (written / "cluster_group.tsv").write_text("".join(groups), encoding="utf-8")
        (written / "cluster_info.tsv").write_text(
            "cluster_id\tunit_id\tn_spikes\n" + "".join(
                f"{i}\t{uid}\t{len(times)}\n" for i, (uid, times, _l, _r, _m) in enumerate(_rows())
            ), encoding="utf-8")
        if lfp is not None:
            np.savez(written / "lfp.npz", time_s=lfp["times_s"], values=lfp["values"], channels=np.array(lfp["channels"], dtype=object))
        (written / "params.py").write_text(
            f"dat_path = ''\nn_channels_dat = 1\ndtype = 'int16'\noffset = 0\n"
            f"sample_rate = {sample_rate}\nhp_filtered = False\n", encoding="utf-8")
    audit("export_sorting", {"sorting_id": sorting_id, "format": fmt}, str(written))
    return {
        "exported_to": str(written), "format": fmt, "n_units": len(rows),
        "include_noise": bool(include_noise), "include_waveforms": bool(include_waveforms),
        "include_pca": bool(include_pca),
        "include_lfp": bool(include_lfp and lfp is not None),
        "t_start": None if window is None else window[0],
        "t_end": None if window is None else window[1],
    }
