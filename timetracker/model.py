"""Core data model.

Three kinds of object move through the pipeline:

    Event    a timestamped fact from one source (a window focus, a calendar
             entry, a sent email). Raw, never edited.
    Span     a contiguous stretch of one activity, derived from events by a
             single source adapter. Still source-local.
    Block    the output of the judgement layer: a stretch of the day assigned
             a category and a project, carrying the provenance that justifies
             it. This is what the dashboard renders and the user edits.

Everything serialises to plain JSON so days can be diffed, version-controlled
and hand-edited without this package present.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from typing import Any

SCHEMA_VERSION = 1


# ---------------------------------------------------------------------------
# time helpers
# ---------------------------------------------------------------------------

def iso(dt: datetime) -> str:
    """Serialise an aware datetime to ISO-8601 with offset."""
    if dt.tzinfo is None:
        raise ValueError(f"refusing to serialise naive datetime: {dt!r}")
    return dt.isoformat(timespec="seconds")


def parse_dt(value: str | datetime) -> datetime:
    """Parse ISO-8601, tolerating the trailing 'Z' that ActivityWatch emits."""
    if isinstance(value, datetime):
        return value
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError(f"timestamp lacks a timezone: {value!r}")
    return dt


def parse_day(value: str | date) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(value.strip())


def overlap_s(a_start: datetime, a_end: datetime,
              b_start: datetime, b_end: datetime) -> float:
    """Seconds of overlap between two intervals; 0 when disjoint."""
    lo = max(a_start, b_start)
    hi = min(a_end, b_end)
    return max(0.0, (hi - lo).total_seconds())


# ---------------------------------------------------------------------------
# provenance
# ---------------------------------------------------------------------------

@dataclass
class Provenance:
    """Why a block says what it says.

    Surfaced verbatim on hover in the dashboard, so `detail` should read as a
    human sentence fragment, not a debug dump.
    """

    source: str                 # "activitywatch" | "gcal" | "gmail" | ...
    kind: str                   # "window" | "event" | "sent" | "log" | "manual"
    detail: str                 # "chiefarchitect.exe - palisades_v3.plan"
    weight: float = 0.5         # contribution to the block's confidence
    duration_s: float = 0.0     # observed seconds backing this evidence
    event_count: int = 0
    ref: str = ""               # source-local id, for drilling back to raw data

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Provenance":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ---------------------------------------------------------------------------
# events and spans
# ---------------------------------------------------------------------------

@dataclass
class Event:
    """A raw timestamped fact from one source."""

    source: str
    kind: str
    start: datetime
    end: datetime
    title: str = ""
    app: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    ref: str = ""

    @property
    def duration_s(self) -> float:
        return (self.end - self.start).total_seconds()

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "kind": self.kind,
            "start": iso(self.start),
            "end": iso(self.end),
            "title": self.title,
            "app": self.app,
            "data": self.data,
            "ref": self.ref,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Event":
        return cls(
            source=d["source"],
            kind=d.get("kind", ""),
            start=parse_dt(d["start"]),
            end=parse_dt(d["end"]),
            title=d.get("title", ""),
            app=d.get("app", ""),
            data=d.get("data", {}) or {},
            ref=d.get("ref", ""),
        )


@dataclass
class Span:
    """A contiguous stretch of one activity, as one source understands it.

    Deliberately carries no category or project. Adapters observe; they do not
    interpret. Everything an adapter learned that might bear on attribution --
    attendees, recipients, plan filenames, paths -- goes in `data` verbatim,
    for the judgement layer to read and decide about.
    """

    source: str
    start: datetime
    end: datetime
    label: str = ""
    app: str = ""
    weight: float = 0.5
    event_count: int = 1
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_s(self) -> float:
        return (self.end - self.start).total_seconds()

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "start": iso(self.start),
            "end": iso(self.end),
            "label": self.label,
            "app": self.app,
            "weight": self.weight,
            "event_count": self.event_count,
            "data": self.data,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Span":
        return cls(
            source=d["source"],
            start=parse_dt(d["start"]),
            end=parse_dt(d["end"]),
            label=d.get("label", ""),
            app=d.get("app", ""),
            weight=d.get("weight", 0.5),
            event_count=d.get("event_count", 1),
            data=d.get("data", {}) or {},
        )


# ---------------------------------------------------------------------------
# blocks
# ---------------------------------------------------------------------------

@dataclass
class Block:
    """A resolved stretch of the day. The unit the user sees and edits."""

    id: str
    start: datetime
    end: datetime
    category: str = "unknown"
    project: str = "unassigned"
    title: str = ""
    confidence: float = 0.5
    provenance: list[Provenance] = field(default_factory=list)
    # Exception, not routine. Provenance already says where a block came from;
    # a note is for the rare judgement that provenance cannot carry, or for the
    # user's own correction. Serialised only when non-empty.
    notes: str = ""
    origin: str = "heuristic"      # "heuristic" | "agent" | "manual"
    flags: list[str] = field(default_factory=list)   # "off_hours", "backfill", ...

    @property
    def duration_s(self) -> float:
        return (self.end - self.start).total_seconds()

    @property
    def hours(self) -> float:
        return self.duration_s / 3600.0

    def to_dict(self) -> dict[str, Any]:
        d = {
            "id": self.id,
            "start": iso(self.start),
            "end": iso(self.end),
            "category": self.category,
            "project": self.project,
            "title": self.title,
            "confidence": round(self.confidence, 3),
            "duration_s": round(self.duration_s),
            "hours": round(self.hours, 3),
            "provenance": [p.to_dict() for p in self.provenance],
            "origin": self.origin,
            "flags": list(self.flags),
        }
        if self.notes:
            d["notes"] = self.notes
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Block":
        return cls(
            id=d["id"],
            start=parse_dt(d["start"]),
            end=parse_dt(d["end"]),
            category=d.get("category", "unknown"),
            project=d.get("project", "unassigned"),
            title=d.get("title", ""),
            confidence=float(d.get("confidence", 0.5)),
            provenance=[Provenance.from_dict(p) for p in d.get("provenance", [])],
            notes=d.get("notes", ""),
            origin=d.get("origin", "heuristic"),
            flags=list(d.get("flags", [])),
        )

    def copy(self) -> "Block":
        return Block.from_dict(self.to_dict())


# ---------------------------------------------------------------------------
# containers
# ---------------------------------------------------------------------------

@dataclass
class SourceReport:
    """What one adapter managed to contribute, and why if it did not.

    Absence is never silent: a source that returns nothing must say whether
    that means "you were idle" or "I could not look".
    """

    name: str
    available: bool
    mode: str = "live"           # live | stub | mcp | disabled
    event_count: int = 0
    span_count: int = 0
    reason: str = ""             # populated when available is False
    detail: str = ""             # only worth surfacing for stub/unavailable
                                 # sources; a healthy one says all it needs to
                                 # with its span count

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SourceReport":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class DayBundle:
    """Everything the deterministic layer could gather for one day.

    This is the agent's input. It is deliberately verbose: the judgement layer
    reads it directly, so it carries raw spans alongside the summary.
    """

    day: date
    timezone: str
    generated_at: datetime
    sources: list[SourceReport] = field(default_factory=list)
    spans: list[Span] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    backfill: bool = False        # True when no live activity data existed
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA_VERSION,
            "day": self.day.isoformat(),
            "timezone": self.timezone,
            "generated_at": iso(self.generated_at),
            "backfill": self.backfill,
            "sources": [s.to_dict() for s in self.sources],
            "spans": [s.to_dict() for s in self.spans],
            "events": [e.to_dict() for e in self.events],
            "notes": list(self.notes),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "DayBundle":
        return cls(
            day=parse_day(d["day"]),
            timezone=d.get("timezone", "UTC"),
            generated_at=parse_dt(d["generated_at"]),
            sources=[SourceReport.from_dict(s) for s in d.get("sources", [])],
            spans=[Span.from_dict(s) for s in d.get("spans", [])],
            events=[Event.from_dict(e) for e in d.get("events", [])],
            backfill=d.get("backfill", False),
            notes=list(d.get("notes", [])),
        )


@dataclass
class ResolvedDay:
    """The judgement layer's output: the AI/heuristic estimate for one day.

    Never mutated by user edits. The dashboard applies the overlay on read, so
    re-resolving a day cannot destroy manual corrections.
    """

    day: date
    timezone: str
    resolved_at: datetime
    blocks: list[Block] = field(default_factory=list)
    origin: str = "heuristic"          # who produced this estimate
    backfill: bool = False
    sources: list[SourceReport] = field(default_factory=list)
    # Short, listed, and only for things worth stopping over before billing --
    # missing sources, synthetic data, single-source allocations. There is no
    # prose summary of the day: the timeline is the summary.
    warnings: list[str] = field(default_factory=list)

    @property
    def total_hours(self) -> float:
        return sum(b.hours for b in self.blocks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA_VERSION,
            "day": self.day.isoformat(),
            "timezone": self.timezone,
            "resolved_at": iso(self.resolved_at),
            "origin": self.origin,
            "backfill": self.backfill,
            "total_hours": round(self.total_hours, 3),
            "warnings": list(self.warnings),
            "sources": [s.to_dict() for s in self.sources],
            "blocks": [b.to_dict() for b in self.blocks],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ResolvedDay":
        return cls(
            day=parse_day(d["day"]),
            timezone=d.get("timezone", "UTC"),
            resolved_at=parse_dt(d["resolved_at"]),
            blocks=[Block.from_dict(b) for b in d.get("blocks", [])],
            origin=d.get("origin", "heuristic"),
            backfill=d.get("backfill", False),
            sources=[SourceReport.from_dict(s) for s in d.get("sources", [])],
            # Days written before summaries were dropped still carry one on
            # disk; it is read and discarded rather than migrated.
            warnings=list(d.get("warnings", [])),
        )


# ---------------------------------------------------------------------------

def new_block_id(day: date, index: int) -> str:
    return f"{day.isoformat()}-b{index:03d}"
