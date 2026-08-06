"""Chief Architect adapter -- STUB.

Chief Architect runs on a different machine, so nothing here touches real data
yet. The stub exists to keep the layers above honest: the agent, dashboard
and /day skill can all be exercised against CAD sessions that carry a filename
and therefore a project, which is the single most valuable signal this system
will eventually have.

Every span it emits is tagged `synthetic: true` and every block built from it
inherits a "stub" flag, so fabricated time is impossible to mistake for
observed time in the dashboard.

To go live:
    1. Point `log_glob` in config.toml at the log directory (a UNC path to the
       CAD machine works, as does a synced folder).
    2. Set `mode = "live"`.
    3. Implement `_collect_live` below against the real log format.
Chief Architect writes session logs with open/save/close lines including the
plan filename; that filename is what maps a session to a project.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, time, timedelta

from ..model import Event, Span, SourceReport
from . import BaseSource


class ChiefArchitectSource(BaseSource):
    name = "chiefarchitect"

    def _collect(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        if self.mode == "live":
            return self._collect_live(day)
        return self._collect_stub(day)

    # -- live (not yet implemented) --------------------------------------

    def _collect_live(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        glob = str(self.conf.get("log_glob", "") or "")
        if not glob:
            return [], [], SourceReport(
                name=self.name, available=False, mode="live",
                reason="mode is live but log_glob is unset in config.toml",
            )
        return [], [], SourceReport(
            name=self.name, available=False, mode="live",
            reason="live log parsing not implemented yet",
            detail=f"would read: {glob}",
        )

    # -- stub -------------------------------------------------------------

    def _collect_stub(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        """Deterministic fake CAD sessions, seeded by the date.

        Same day in, same sessions out, so the dashboard does not shimmer
        between runs. Weekends produce nothing.
        """
        if day.weekday() >= 5:
            return [], [], SourceReport(
                name=self.name, available=True, mode="stub",
                detail="stub: weekend, no CAD sessions generated",
            )

        rnd = _seeded_ints(day.isoformat(), 8)
        candidates = [p for p in self.cfg.projects
                      if p.active and p.id not in ("unassigned", "internal")]
        if not candidates:
            return [], [], SourceReport(
                name=self.name, available=True, mode="stub",
                detail="stub: no active projects configured",
            )

        project = candidates[rnd[0] % len(candidates)]
        plan_file = f"{project.id}_v{1 + rnd[1] % 4}.plan"

        # One or two sessions, late morning and mid afternoon.
        sessions: list[tuple[datetime, datetime]] = []
        morning_start = _at(day, 9, 30, self.cfg) + timedelta(minutes=rnd[2] % 60)
        sessions.append((morning_start, morning_start + timedelta(minutes=75 + rnd[3] % 70)))

        if rnd[4] % 3 != 0:
            afternoon_start = _at(day, 13, 30, self.cfg) + timedelta(minutes=rnd[5] % 90)
            sessions.append((afternoon_start,
                             afternoon_start + timedelta(minutes=60 + rnd[6] % 90)))

        spans: list[Span] = []
        events: list[Event] = []
        for i, (s, e) in enumerate(sessions):
            label = f"{plan_file} (stub)"
            events.append(Event(
                source=self.name, kind="log", start=s, end=e,
                title=f"session open {plan_file}", app="chiefarchitect.exe",
                data={"plan_file": plan_file, "synthetic": True},
                ref=f"stub-{day.isoformat()}-{i}",
            ))
            spans.append(Span(
                source=self.name, start=s, end=e,
                label=label, app="chiefarchitect.exe",
                weight=0.85,
                data={"plan_file": plan_file, "synthetic": True, "stub": True},
            ))

        return spans, events, SourceReport(
            name=self.name, available=True, mode="stub",
            span_count=len(spans), event_count=len(events),
            detail=f"STUB DATA -- {len(spans)} synthetic session(s) on {plan_file}; "
                   f"not real activity",
        )


# ---------------------------------------------------------------------------

def _at(day: date, hour: int, minute: int, cfg) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=cfg.tz)


def _seeded_ints(seed: str, n: int) -> list[int]:
    digest = hashlib.sha256(seed.encode()).digest()
    return [digest[i] for i in range(n)]
