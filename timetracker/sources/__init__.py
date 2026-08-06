"""Source adapters.

Every adapter answers one question: "what do you know about this day?" and
returns spans, raw events, and a report. The report is mandatory and must
distinguish two very different silences:

    available=True,  spans=[]   -> "I looked, you did nothing here."
    available=False, reason=... -> "I could not look."

The judgement layer treats those completely differently, so an adapter must
never collapse the second into the first.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from ..config import Config
from ..model import Event, Span, SourceReport


class Source(Protocol):
    name: str

    def collect(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        ...


class BaseSource:
    """Shared plumbing. Subclasses implement `_collect`."""

    name: str = "base"

    def __init__(self, cfg: Config, store=None):
        self.cfg = cfg
        self.store = store
        self.conf = cfg.source(self.name)

    @property
    def mode(self) -> str:
        return self.conf.mode

    def collect(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        if not self.conf.enabled:
            return [], [], SourceReport(
                name=self.name, available=False, mode="disabled",
                reason="disabled in config.toml",
            )
        try:
            return self._collect(day)
        except Exception as exc:  # an adapter failing must not sink the run
            return [], [], SourceReport(
                name=self.name, available=False, mode=self.mode,
                reason=f"{type(exc).__name__}: {exc}",
            )

    def _collect(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        raise NotImplementedError

    def _report(self, spans: list[Span], events: list[Event], **kw) -> SourceReport:
        return SourceReport(
            name=self.name,
            available=kw.pop("available", True),
            mode=kw.pop("mode", self.mode),
            span_count=len(spans),
            event_count=len(events),
            **kw,
        )


def build_sources(cfg: Config, store=None) -> list[BaseSource]:
    """Instantiate every adapter.

    Order matters only for tie-breaking: earlier sources win equal-weight
    conflicts, so high-trust signals (calendar, CAD logs) precede window focus.
    """
    from .gcal import GCalSource
    from .chiefarchitect import ChiefArchitectSource
    from .gmail import GmailSource
    from .zoom import ZoomSource
    from .outlook import OutlookSource
    from .activitywatch import ActivityWatchSource

    return [
        GCalSource(cfg, store),
        ChiefArchitectSource(cfg, store),
        GmailSource(cfg, store),
        ZoomSource(cfg, store),
        OutlookSource(cfg, store),
        ActivityWatchSource(cfg, store),
    ]


__all__ = ["Source", "BaseSource", "build_sources"]
