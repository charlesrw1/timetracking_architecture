"""Configuration loading.

Uses stdlib `tomllib` (Python 3.11+), so the package has zero dependencies.
Config is read-only at runtime: the dashboard edits *overlays*, never config.
Adding a project or retuning a parameter is a deliberate act of editing
config/config.toml.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .model import parse_day

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "config.toml"
CONTEXT_PATH = ROOT / "config" / "context.md"
DATA_DIR = ROOT / "data"


@dataclass
class Category:
    id: str
    label: str
    color: str = "#888888"
    billable: bool = False


@dataclass
class Project:
    """A job, as an identifier the system can store and colour.

    Deliberately holds no matching terms. What makes a window title, a plan
    file or an email *belong* to this project is described in prose in
    config/context.md and decided by the judgement layer, which can read the
    document, follow the folder it sits in, and weigh the owner's name against
    the address. A substring list could never do that, and pretending
    otherwise silently mis-bills.
    """

    id: str
    label: str
    client: str = ""
    color: str = "#888888"
    active: bool = True


@dataclass
class SourceConfig:
    name: str
    enabled: bool = True
    mode: str = "stub"
    options: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.options.get(key, default)


class Config:
    """Parsed configuration with a few conveniences layered on top."""

    def __init__(self, raw: dict[str, Any], path: Path):
        self.raw = raw
        self.path = path

        general = raw.get("general", {})
        self.timezone_name: str = general.get("timezone", "UTC")
        self.tz = ZoneInfo(self.timezone_name)
        self.work_day_start: time = _parse_time(general.get("work_day_start", "00:00"))
        self.work_day_end: time = _parse_time(general.get("work_day_end", "23:59"))
        self.max_day_hours: float = float(general.get("max_day_hours", 24.0))

        self.tunables: dict[str, float] = {
            k: float(v) for k, v in raw.get("tunables", {}).items()
        }

        self.categories: list[Category] = [
            Category(**{k: v for k, v in c.items() if k in Category.__dataclass_fields__})
            for c in raw.get("categories", [])
        ]
        self.projects: list[Project] = [
            Project(**{k: v for k, v in p.items() if k in Project.__dataclass_fields__})
            for p in raw.get("projects", [])
        ]

        self.sources: dict[str, SourceConfig] = {}
        for name, block in raw.get("sources", {}).items():
            block = dict(block)
            self.sources[name] = SourceConfig(
                name=name,
                enabled=bool(block.pop("enabled", True)),
                mode=str(block.pop("mode", "stub")),
                options=block,
            )

    # -- lookups ---------------------------------------------------------

    def tunable(self, key: str, default: float) -> float:
        return self.tunables.get(key, default)

    def category(self, cid: str) -> Category:
        for c in self.categories:
            if c.id == cid:
                return c
        return Category(id=cid, label=cid.title(), color="#888888", billable=False)

    def project(self, pid: str) -> Project:
        for p in self.projects:
            if p.id == pid:
                return p
        return Project(id=pid, label=pid.title(), color="#888888")

    def category_ids(self) -> list[str]:
        return [c.id for c in self.categories]

    def project_ids(self) -> list[str]:
        return [p.id for p in self.projects]

    def source(self, name: str) -> SourceConfig:
        return self.sources.get(name, SourceConfig(name=name, enabled=False, mode="disabled"))

    # -- day boundaries --------------------------------------------------

    def day_bounds(self, day: date) -> tuple[datetime, datetime]:
        """Local midnight-to-midnight bounds for a day, as aware datetimes."""
        start = datetime.combine(day, time(0, 0), tzinfo=self.tz)
        return start, start + timedelta(days=1)

    def work_bounds(self, day: date) -> tuple[datetime, datetime]:
        """Configured working-hours window for a day."""
        return (
            datetime.combine(day, self.work_day_start, tzinfo=self.tz),
            datetime.combine(day, self.work_day_end, tzinfo=self.tz),
        )

    def is_off_hours(self, start: datetime, end: datetime) -> bool:
        """True when a block sits mostly outside configured working hours."""
        ws, we = self.work_bounds(start.astimezone(self.tz).date())
        total = (end - start).total_seconds()
        if total <= 0:
            return False
        inside = max(0.0, (min(end, we) - max(start, ws)).total_seconds())
        return inside < total / 2

    # -- paths -----------------------------------------------------------

    @property
    def data_dir(self) -> Path:
        return DATA_DIR

    @property
    def context_path(self) -> Path:
        """The natural-language brief the judgement layer reads.

        config.toml declares *identifiers* -- which project ids exist, what
        colour they render, what the day bounds are. context.md describes what
        those identifiers mean: who the client is, what the address is, which
        programs tend to indicate which kind of work. Prose, because the reader
        is a model and the distinctions are not expressible as rules.
        """
        return CONTEXT_PATH

    def context(self) -> str:
        """Read the brief, or return "" if the user has not written one."""
        try:
            return CONTEXT_PATH.read_text(encoding="utf-8")
        except OSError:
            return ""

    def to_public_dict(self) -> dict[str, Any]:
        """The slice the dashboard and the agent need to know about."""
        return {
            "timezone": self.timezone_name,
            "work_day_start": self.work_day_start.strftime("%H:%M"),
            "work_day_end": self.work_day_end.strftime("%H:%M"),
            "max_day_hours": self.max_day_hours,
            "tunables": self.tunables,
            "categories": [c.__dict__ for c in self.categories],
            "projects": [p.__dict__ for p in self.projects],
            "sources": {
                n: {"enabled": s.enabled, "mode": s.mode}
                for n, s in self.sources.items()
            },
        }


def _parse_time(value: str) -> time:
    hh, _, mm = value.partition(":")
    return time(int(hh), int(mm or 0))



_cache: tuple[float, Config] | None = None


def load_config(path: Path | None = None, use_cache: bool = True) -> Config:
    """Load config, re-reading when the file changes on disk."""
    global _cache
    path = path or CONFIG_PATH
    if not path.exists():
        raise FileNotFoundError(f"config not found: {path}")

    mtime = path.stat().st_mtime
    if use_cache and _cache is not None and _cache[0] == mtime:
        return _cache[1]

    with path.open("rb") as fh:
        raw = tomllib.load(fh)
    cfg = Config(raw, path)
    if use_cache:
        _cache = (mtime, cfg)
    return cfg
