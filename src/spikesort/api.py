"""FastAPI backend for the web UI — same core as MCP."""
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pathlib import Path
from . import core

app = FastAPI(title="SpikeSort Studio")

@app.get("/", response_class=HTMLResponse)
def index():
    return (Path(__file__).parent.parent.parent / "web" / "index.html").read_text()

@app.get("/api/recordings")
def recordings(): return [core.asdict(r) for r in core.RECORDINGS.values()]

@app.post("/api/demo")
def demo():
    rec, sort = core.make_synthetic()
    return {"recording": core.asdict(rec), "sorting_id": sort.id, "units": core.compute_quality_metrics(sort.id)}

@app.get("/api/sorters")
def sorters(): return core.list_sorters()

@app.get("/api/sortings/{sorting_id}/units")
def units(sorting_id: str): return core.compute_quality_metrics(sorting_id)

@app.post("/api/sortings/{sorting_id}/label")
def label(sorting_id: str, payload: dict): return core.label_units(sorting_id, payload["unit_ids"], payload["label"])
