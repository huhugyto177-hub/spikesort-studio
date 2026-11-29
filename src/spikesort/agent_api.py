"""JSON API on 127.0.0.1 for an agent sharing the desktop process.

The desktop window holds the opened file. Call this API instead of starting a
second parser. A separate MCP server has its own memory and must call open_session.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import core

_SERVER = None


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        return

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def _send(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _parts(self):
        parsed = urlparse(self.path)
        parts = [item for item in parsed.path.split("/") if item]
        return parts, parse_qs(parsed.query)

    def do_GET(self):
        try:
            self._send(200, self._get())
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
        except KeyError as exc:
            self._send(404, {"error": str(exc)})
        except Exception as exc:
            code = 409 if "already opening" in str(exc) else 500
            self._send(code, {"error": str(exc)})

    def do_POST(self):
        try:
            self._send(200, self._post())
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
        except Exception as exc:
            code = 409 if "already opening" in str(exc) else 500
            self._send(code, {"error": str(exc)})

    def _get(self):
        parts, query = self._parts()
        if not parts or parts == ["capabilities"]:
            return {
                "app": "spikesort-studio",
                "agent_api": f"http://127.0.0.1:{_SERVER.server_address[1]}" if _SERVER else None,
                "formats": core.list_formats(),
                "routes": [
                    "GET /session",
                    "GET /formats",
                    "GET /recordings",
                    "GET /recordings/{id}/streams",
                    "GET /recordings/{id}/trace?stream=&channel=&t_start=&t_stop=",
                    "GET /recordings/{id}/events",
                    "GET /sortings/{id}/units",
                    "GET /sortings/{id}/pca?channel=",
                    "GET /sortings/{id}/peth?unit_id=&event_index=",
                    "POST /open {path, format}",
                    "POST /sortings/{id}/label {unit_ids, label}",
                    "POST /sortings/{id}/combine {unit_ids}",
                    "POST /sortings/{id}/export {format, output_path, include_noise, include_waveforms, include_pca, t_start, t_end}",
                ],
                "note": "This API uses the process that is already running. Pass the path from GET /session to POST /open and it will reuse the loaded file.",
            }
        if parts == ["formats"]:
            return core.list_formats()
        if parts == ["session"]:
            if core.SESSION_PATH.exists():
                return json.loads(core.SESSION_PATH.read_text(encoding="utf-8"))
            return {"recordings": [core.asdict(item) for item in core.RECORDINGS.values()]}
        if parts == ["recordings"]:
            return [core.asdict(item) for item in core.RECORDINGS.values()]
        if len(parts) == 2 and parts[0] == "recordings":
            return core.describe_recording(parts[1])
        if len(parts) == 3 and parts[0] == "recordings" and parts[2] == "streams":
            return core.list_continuous(parts[1])
        if len(parts) == 3 and parts[0] == "recordings" and parts[2] == "events":
            return core.list_events(parts[1])
        if len(parts) == 3 and parts[0] == "recordings" and parts[2] == "trace":
            def one(name, default=None):
                values = query.get(name)
                return values[0] if values else default
            return core.read_continuous(
                parts[1], one("stream", 0), one("channel", 0),
                float(one("t_start", 0)),
                None if one("t_stop") is None else float(one("t_stop")),
                int(one("max_points", 2000)),
            )
        if len(parts) == 3 and parts[0] == "sortings" and parts[2] == "units":
            return core.list_units(parts[1])
        if len(parts) == 3 and parts[0] == "sortings" and parts[2] == "pca":
            return core.channel_pca(parts[1], query.get("channel", [None])[0])
        if len(parts) == 3 and parts[0] == "sortings" and parts[2] == "peth":
            return core.unit_peth(
                parts[1], query["unit_id"][0], int(query["event_index"][0]),
                float(query.get("pre_s", ["1"])[0]),
                float(query.get("post_s", ["2"])[0]),
                float(query.get("bin_s", ["0.01"])[0]),
            )
        raise KeyError("unknown path")

    def _post(self):
        parts, _query = self._parts()
        body = self._body()
        if parts == ["open"]:
            return core.open_session(body["path"], body.get("format") or "auto")
        if len(parts) == 3 and parts[0] == "sortings" and parts[2] == "label":
            return core.label_units(parts[1], body["unit_ids"], body["label"])
        if len(parts) == 3 and parts[0] == "sortings" and parts[2] == "combine":
            return core.combine_units(parts[1], body["unit_ids"])
        if len(parts) == 3 and parts[0] == "sortings" and parts[2] == "export":
            return core.export_sorting(
                parts[1], body.get("format") or "csv", body.get("output_path"),
                bool(body.get("include_noise", False)),
                bool(body.get("include_waveforms", False)),
                bool(body.get("include_pca", False)),
                body.get("t_start"), body.get("t_end"),
                bool(body.get("include_lfp", False)),
            )
        raise KeyError("unknown path")


def start(port: int = 8765):
    """Start the agent API if it is not already running. Returns the port."""
    global _SERVER
    if _SERVER is not None:
        return _SERVER.server_address[1]
    for candidate in range(port, port + 10):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", candidate), _Handler)
        except OSError:
            continue
        _SERVER = server
        threading.Thread(target=server.serve_forever, name="spikesort-agent", daemon=True).start()
        return candidate
    return None
