"""Dashboard server.

    py -m timetracker.server            # http://127.0.0.1:8787

Stdlib only, bound to loopback. This is a single-user tool holding a business's
working history; it has no authentication, so it must not listen on anything
but localhost. `--host` exists for the case where you knowingly put it behind
something else, and warns when you use it.

API
    GET    /api/config
    GET    /api/overview
    GET    /api/day/<date>
    GET    /api/week/<date>
    GET    /api/range?start=&end=
    GET    /api/project/<id>?start=&end=
    POST   /api/day/<date>/op          {op: "...", ...}
    POST   /api/day/<date>/undo
    POST   /api/day/<date>/collect     re-gather evidence (does not estimate)
    DELETE /api/day/<date>/overlay     discard all manual edits for the day
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .collect import collect_day
from .config import ROOT, load_config
from .model import parse_day
from .overlay import validate_op
from .report import (
    day_payload, overview_payload, project_payload, range_payload, week_bounds,
)
from .store import Store

WEB_DIR = ROOT / "web"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class Handler(BaseHTTPRequestHandler):
    server_version = "TimeTracker/0.1"

    # -- plumbing --------------------------------------------------------

    def log_message(self, fmt: str, *args) -> None:
        if self.server.verbose:            # type: ignore[attr-defined]
            sys.stderr.write(f"  {self.address_string()} {fmt % args}\n")

    def _send_json(self, payload, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=_json_default).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.is_file():
            self._send_json({"error": "not found"}, 404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type",
                         _CONTENT_TYPES.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ApiError(400, f"invalid JSON body: {exc}")

    @property
    def ctx(self):
        return self.server.ctx          # type: ignore[attr-defined]

    # -- routing ---------------------------------------------------------

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        try:
            if path.startswith("/api/"):
                self._send_json(self._route_get(path, query))
                return
        except ApiError as exc:
            self._send_json({"error": exc.message}, exc.status)
            return
        except Exception as exc:
            self._send_json({"error": f"{type(exc).__name__}: {exc}"}, 500)
            return

        # static
        if path in ("/", "/index.html"):
            self._send_file(WEB_DIR / "index.html")
            return
        rel = path.lstrip("/")
        target = (WEB_DIR / rel).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())):
            self._send_json({"error": "forbidden"}, 403)
            return
        self._send_file(target)

    def do_POST(self) -> None:
        try:
            self._send_json(self._route_post(urlparse(self.path).path))
        except ApiError as exc:
            self._send_json({"error": exc.message}, exc.status)
        except Exception as exc:
            self._send_json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    def do_DELETE(self) -> None:
        try:
            self._send_json(self._route_delete(urlparse(self.path).path))
        except ApiError as exc:
            self._send_json({"error": exc.message}, exc.status)
        except Exception as exc:
            self._send_json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    # -- handlers --------------------------------------------------------

    def _route_get(self, path: str, query: dict) -> dict:
        cfg, store = self.ctx.refresh()
        parts = [p for p in path.split("/") if p][1:]      # drop "api"

        if parts == ["config"]:
            return cfg.to_public_dict()

        if parts == ["overview"]:
            return overview_payload(cfg, store)

        if len(parts) == 2 and parts[0] == "day":
            return day_payload(_day(parts[1]), cfg, store)

        if len(parts) == 2 and parts[0] == "week":
            start, end = week_bounds(_day(parts[1]))
            payload = range_payload(start, end, cfg, store)
            payload["kind"] = "week"
            return payload

        if parts == ["range"]:
            start = _day(_one(query, "start"))
            end = _day(_one(query, "end"))
            if end < start:
                raise ApiError(400, "end is before start")
            return range_payload(start, end, cfg, store)

        if len(parts) == 2 and parts[0] == "project":
            # Default to the full span of resolved history, so a project page
            # opened without a range shows the whole job rather than nothing.
            known = store.resolved_days()
            today = datetime.now(cfg.tz).date()
            fallback_start = known[0] if known else today
            fallback_end = known[-1] if known else today
            start = _day(query["start"][0]) if query.get("start") else fallback_start
            end = _day(query["end"][0]) if query.get("end") else fallback_end
            return project_payload(parts[1], start, end, cfg, store)

        raise ApiError(404, f"no such endpoint: {path}")

    def _route_post(self, path: str) -> dict:
        cfg, store = self.ctx.refresh()
        parts = [p for p in path.split("/") if p][1:]

        if len(parts) == 3 and parts[0] == "day":
            day = _day(parts[1])
            action = parts[2]

            if action == "op":
                op = self._read_body()
                error = validate_op(op, cfg)
                if error:
                    raise ApiError(400, error)
                with self.ctx.lock:
                    store.append_op(day, op)
                return day_payload(day, cfg, store)

            if action == "undo":
                with self.ctx.lock:
                    overlay = store.load_overlay(day)
                    if not overlay.get("ops"):
                        raise ApiError(400, "nothing to undo")
                    overlay["ops"].pop()
                    store.save_overlay(day, overlay)
                return day_payload(day, cfg, store)

            if action == "collect":
                # Re-gathers the evidence. It deliberately does NOT produce an
                # estimate: there is no rule engine here to produce one. The
                # dashboard cannot resolve a day, because resolving requires
                # reading the practice brief and weighing ambiguous titles,
                # and that happens in the /day skill.
                with self.ctx.lock:
                    bundle = collect_day(day, cfg, store)
                    store.save_bundle(bundle)
                payload = day_payload(day, cfg, store)
                payload["collected"] = {
                    "spans": len(bundle.spans),
                    "backfill": bundle.backfill,
                    "message": f"Evidence refreshed. Run  /day {day.isoformat()}  "
                               f"in Claude Code to allocate it.",
                }
                return payload

        raise ApiError(404, f"no such endpoint: {path}")

    def _route_delete(self, path: str) -> dict:
        cfg, store = self.ctx.refresh()
        parts = [p for p in path.split("/") if p][1:]

        if len(parts) == 3 and parts[0] == "day" and parts[2] == "overlay":
            day = _day(parts[1])
            with self.ctx.lock:
                store.clear_overlay(day)
            return day_payload(day, cfg, store)

        raise ApiError(404, f"no such endpoint: {path}")


# ---------------------------------------------------------------------------

class Context:
    """Shared config/store, reloaded when config.toml changes on disk."""

    def __init__(self):
        self.lock = threading.Lock()
        self._cfg = load_config()
        self._store = Store(self._cfg)

    def refresh(self):
        cfg = load_config()             # cached on mtime
        if cfg is not self._cfg:
            self._cfg = cfg
            self._store = Store(cfg)
        return self._cfg, self._store


def _json_default(obj):
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    raise TypeError(f"not JSON serialisable: {type(obj)}")


def _day(value: str | None) -> date:
    if not value:
        raise ApiError(400, "missing date")
    try:
        return parse_day(value)
    except ValueError:
        raise ApiError(400, f"bad date: {value!r} (expected YYYY-MM-DD)")


def _one(query: dict, key: str, default=...):
    values = query.get(key)
    if not values:
        if default is ...:
            raise ApiError(400, f"missing query parameter: {key}")
        return default
    return values[0]


def serve(host: str = "127.0.0.1", port: int = 8787,
          open_browser: bool = True, verbose: bool = False) -> int:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.ctx = Context()               # type: ignore[attr-defined]
    httpd.verbose = verbose             # type: ignore[attr-defined]

    url = f"http://{host}:{port}"
    print(f"TimeTracker dashboard -> {url}")
    if host not in ("127.0.0.1", "localhost"):
        print("  WARNING: bound beyond loopback with no authentication; "
              "anyone who can reach this port can read your work history.")
    print("  Ctrl-C to stop")

    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="timetracker.server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    return serve(args.host, args.port, not args.no_browser, args.verbose)


if __name__ == "__main__":
    sys.exit(main())
