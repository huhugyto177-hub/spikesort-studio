"""Saves channel annotations next to the app so a later training step can read them.

The main server keeps the open recording in memory. This small server only
reads and writes annotations/teacher.json, so a review can be saved without
reloading the PLX.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "annotations" / "teacher.json"
MODEL = ROOT.with_name("model.json")


class Handler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if self.path.split("?", 1)[0] != "/annotations":
            self.send_error(404)
            return
        raw = ROOT.read_text(encoding="utf-8") if ROOT.exists() else "{}"
        body = raw.encode("utf-8")
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/annotations":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        ROOT.parent.mkdir(parents=True, exist_ok=True)
        ROOT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        if isinstance(payload, dict) and payload.get("model"):
            MODEL.write_text(json.dumps(payload["model"], indent=2), encoding="utf-8")
        body = b'{"ok":true}'
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8010), Handler).serve_forever()
