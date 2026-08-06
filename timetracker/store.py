"""On-disk storage.

Layout under data/:

    bundles/YYYY-MM-DD.json    what the deterministic layer gathered
    inbox/YYYY-MM-DD.<src>.json  MCP payloads dropped in by the /day skill
    days/YYYY-MM-DD.json       the agent's estimate for the day
    overlays/YYYY-MM-DD.json   the user's manual edit ops

The split between days/ and overlays/ is the load-bearing idea: re-resolving a
day rewrites days/ and leaves overlays/ untouched, so an agent re-run can never
clobber a correction the user made by hand.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from .config import Config, load_config
from .model import DayBundle, ResolvedDay, parse_day
from .overlay import new_block_id


class Store:
    def __init__(self, cfg: Config | None = None, data_dir: Path | None = None):
        self.cfg = cfg or load_config()
        self.root = data_dir or self.cfg.data_dir
        for sub in ("bundles", "inbox", "days", "overlays", "exports"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    # -- paths -----------------------------------------------------------

    def bundle_path(self, day: date) -> Path:
        return self.root / "bundles" / f"{day.isoformat()}.json"

    def day_path(self, day: date) -> Path:
        return self.root / "days" / f"{day.isoformat()}.json"

    def overlay_path(self, day: date) -> Path:
        return self.root / "overlays" / f"{day.isoformat()}.json"

    def inbox_path(self, day: date, source: str) -> Path:
        return self.root / "inbox" / f"{day.isoformat()}.{source}.json"

    # -- generic io ------------------------------------------------------

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except json.JSONDecodeError as exc:
            raise ValueError(f"corrupt JSON in {path}: {exc}") from exc

    @staticmethod
    def _write_json(path: Path, payload: dict[str, Any]) -> None:
        """Atomic write, so an interrupted run cannot leave a half-written day."""
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    # -- bundles ---------------------------------------------------------

    def save_bundle(self, bundle: DayBundle) -> Path:
        path = self.bundle_path(bundle.day)
        self._write_json(path, bundle.to_dict())
        return path

    def load_bundle(self, day: date) -> DayBundle | None:
        raw = self._read_json(self.bundle_path(day))
        return DayBundle.from_dict(raw) if raw else None

    # -- inbox (MCP drop-off) --------------------------------------------

    def save_inbox(self, day: date, source: str, payload: dict[str, Any]) -> Path:
        path = self.inbox_path(day, source)
        payload = dict(payload)
        payload.setdefault("_written_at", datetime.now(self.cfg.tz).isoformat(timespec="seconds"))
        self._write_json(path, payload)
        return path

    def load_inbox(self, day: date, source: str) -> dict[str, Any] | None:
        return self._read_json(self.inbox_path(day, source))

    # -- resolved days ---------------------------------------------------

    def save_day(self, resolved: ResolvedDay) -> Path:
        path = self.day_path(resolved.day)
        self._write_json(path, resolved.to_dict())
        return path

    def load_day(self, day: date) -> ResolvedDay | None:
        raw = self._read_json(self.day_path(day))
        return ResolvedDay.from_dict(raw) if raw else None

    def has_day(self, day: date) -> bool:
        return self.day_path(day).exists()

    # -- overlays --------------------------------------------------------

    def load_overlay(self, day: date) -> dict[str, Any]:
        raw = self._read_json(self.overlay_path(day))
        if not raw:
            return {"day": day.isoformat(), "ops": []}
        raw.setdefault("ops", [])
        return raw

    def save_overlay(self, day: date, overlay: dict[str, Any]) -> Path:
        overlay = dict(overlay)
        overlay["day"] = day.isoformat()
        overlay["updated_at"] = datetime.now(self.cfg.tz).isoformat(timespec="seconds")
        path = self.overlay_path(day)
        self._write_json(path, overlay)
        return path

    def append_op(self, day: date, op: dict[str, Any]) -> dict[str, Any]:
        overlay = self.load_overlay(day)
        op = dict(op)
        op.setdefault("at", datetime.now(self.cfg.tz).isoformat(timespec="seconds"))
        op.setdefault("seq", len(overlay["ops"]) + 1)
        if (op.get("op") or op.get("kind")) == "create":
            # Pin the new block's id here, once, rather than letting the replay
            # invent one: the id has to be the same on every read of the day or
            # later edits to that block cannot find it.
            op.setdefault("block_id", new_block_id())
        overlay["ops"].append(op)
        self.save_overlay(day, overlay)
        return overlay

    def clear_overlay(self, day: date) -> None:
        self.overlay_path(day).unlink(missing_ok=True)

    # -- enumeration -----------------------------------------------------

    def resolved_days(self) -> list[date]:
        out = []
        for path in sorted((self.root / "days").glob("*.json")):
            try:
                out.append(parse_day(path.stem))
            except ValueError:
                continue
        return out

    def day_range(self, start: date, end: date) -> Iterator[date]:
        """Inclusive iteration over a date range."""
        cur = start
        while cur <= end:
            yield cur
            cur += timedelta(days=1)
