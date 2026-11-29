"""FastAPI backend for the web UI — same core as MCP."""
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from pathlib import Path
import json
import threading
import traceback
from . import core

app = FastAPI(title="SpikeSort Studio")
JOBS: dict[str, dict] = {}


class LoadRequest(BaseModel):
    path: str
    format: str = "auto"


class SortRequest(BaseModel):
    sorter: str = "tridesclous2"
    max_seconds: float | None = 300


class LabelRequest(BaseModel):
    unit_ids: list[str]
    label: str


def _job(fn, message: str):
    if any(j["status"] == "running" for j in JOBS.values()):
        raise HTTPException(409, "A file is already opening. Wait for it to finish.")
    jid = core._id("job")
    JOBS[jid] = {"id": jid, "status": "running", "message": message, "progress": 0.0, "result": None}

    def run():
        try:
            JOBS[jid]["result"] = fn(jid)
            JOBS[jid]["status"] = "done"
            JOBS[jid]["progress"] = 1.0
            JOBS[jid]["message"] = "Finished."
        except Exception as exc:
            JOBS[jid]["status"] = "error"
            JOBS[jid]["message"] = str(exc)
            JOBS[jid]["trace"] = traceback.format_exc(limit=4)

    threading.Thread(target=run, daemon=True).start()
    return JOBS[jid]


@app.get("/", response_class=HTMLResponse)
def index():
    return (Path(__file__).resolve().parents[2] / "web" / "index.html").read_text(encoding="utf-8")


@app.get("/api/recordings")
def recordings():
    return [core.asdict(r) for r in core.RECORDINGS.values()]


@app.get("/api/sorters")
def sorters():
    return core.list_sorters()


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "unknown job")
    return JOBS[job_id]


@app.post("/api/demo")
def demo():
    rec, sort = core.make_synthetic()
    core.auto_label_units(sort.id)
    return {"recording": core.describe_recording(rec.id), "sorting_id": sort.id, "units": core.compute_quality_metrics(sort.id)}


@app.post("/api/load")
def load(body: LoadRequest):
    path = body.path.strip().strip('"')
    if not path:
        raise HTTPException(400, "Enter a file path.")
    if path != "synthetic" and not Path(path).exists():
        raise HTTPException(400, f"Path not found: {path}")

    def work(jid):
        JOBS[jid]["message"] = "Opening the file. A large PLX often takes several minutes."
        JOBS[jid]["progress"] = 0.01
        import neo.rawio.plexonrawio as plx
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
                    JOBS[jid]["progress"] = round(start + (self.n / self.total) * (end - start), 4)
                    JOBS[jid]["message"] = getattr(self, "desc", None) or "Reading file"
                return shown

        plx.tqdm = Hook
        plx.trange = lambda *args, **kwargs: Hook(range(*args), **kwargs)
        try:
            rec = core.load_recording(path, body.format)
            JOBS[jid]["progress"] = 0.97
            JOBS[jid]["message"] = "Reading spike snippets stored in the file."
            snippets = None
            try:
                snippets = core.import_existing_spikes(rec["id"])
            except Exception as exc:
                snippets = {"error": str(exc)}
            if snippets and snippets.get("sorting_id"):
                JOBS[jid]["progress"] = 0.99
                JOBS[jid]["message"] = "Identifying good units."
                snippets["auto_labels"] = core.auto_label_units(snippets["sorting_id"])
            return {"recording": core.describe_recording(rec["id"]), "snippets": snippets}
        finally:
            plx.tqdm = orig_tqdm
            plx.trange = orig_trange

    return _job(work, "Queued.")


@app.post("/api/recordings/{recording_id}/sort")
def sort_recording(recording_id: str, body: SortRequest):
    if recording_id not in core.RECORDINGS:
        raise HTTPException(404, "unknown recording")
    rec = core.RECORDINGS[recording_id]
    if rec.sampling_frequency < 10000:
        raise HTTPException(
            400,
            f"Continuous data is {rec.sampling_frequency:.0f} Hz. "
            "Raw sorting needs wideband or SPKC, usually 20–40 kHz. "
            "Use the spike snippets already in the file, or open a wideband recording.",
        )

    def work(jid):
        rid = recording_id
        if body.max_seconds and rec.duration_s > body.max_seconds:
            JOBS[jid]["message"] = f"Using the first {body.max_seconds:.0f} seconds."
            rid = core.slice_recording(recording_id, max_seconds=body.max_seconds)["id"]
        JOBS[jid]["message"] = "Preprocessing: bandpass 300–6000 Hz, common reference, bad channels."
        pp = core.preprocess_recording(rid)
        JOBS[jid]["message"] = f"Sorting with {body.sorter}. This can take a while."
        return core.run_sorting(pp["id"], sorter=body.sorter)

    return _job(work, "Queued.")


@app.get("/api/sortings/{sorting_id}/units")
def units(sorting_id: str):
    try:
        return core.compute_quality_metrics(sorting_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/sortings/{sorting_id}/pca")
def pca(sorting_id: str, channel: str | None = None):
    try:
        return core.channel_pca(sorting_id, channel)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/sortings/{sorting_id}/waveforms")
def waveforms(sorting_id: str, channel: str):
    try:
        payload = core.channel_waveforms_blob(sorting_id, channel)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(content=payload, media_type="application/octet-stream")


@app.get("/api/sortings/{sorting_id}/preview")
def preview(sorting_id: str, unit_id: str, max_waveforms: int = 80):
    try:
        return core.unit_preview(sorting_id, unit_id, max_waveforms=max(8, min(max_waveforms, 200)))
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/sortings/{sorting_id}/auto-label")
def auto_label(sorting_id: str):
    try:
        summary = core.auto_label_units(sorting_id)
        return {"summary": summary, "units": core.compute_quality_metrics(sorting_id)}
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/sortings/{sorting_id}/label")
def label(sorting_id: str, body: LabelRequest):
    try:
        core.label_units(sorting_id, body.unit_ids, body.label)
        return core.compute_quality_metrics(sorting_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/sortings/{sorting_id}/export")
def export(sorting_id: str):
    try:
        return core.export_sorting(sorting_id, format="csv")
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


_NOTES = Path(__file__).resolve().parents[2] / "annotations" / "teacher.json"


@app.get("/api/annotations")
def read_annotations():
    if not _NOTES.exists():
        return {}
    return json.loads(_NOTES.read_text(encoding="utf-8"))


class NotesRequest(BaseModel):
    file: str = ""
    seeded: bool = False
    labels: dict = {}
    merges: list = []
    reviewed: list = []
    model: dict | None = None


@app.post("/api/annotations")
def write_annotations(body: NotesRequest):
    _NOTES.parent.mkdir(parents=True, exist_ok=True)
    _NOTES.write_text(body.model_dump_json(indent=2), encoding="utf-8")
    return {"ok": True}
