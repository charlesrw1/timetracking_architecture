"""ActivityWatch adapter -- the only live activity source.

Pulls the window-focus and AFK buckets from the local aw-server, intersects
them so that idle time is removed, and emits one span per contiguous stretch
of a given app+title.

Two behaviours matter downstream:

* Days before `data_begins` report available=False. ActivityWatch cannot
  retroactively know about a day it was not running for, and pretending
  otherwise would make every backfilled day look like a day off.
* Short AFK gaps are absorbed rather than splitting a block, governed by the
  `afk_absorb_s` tunable. Looking away from the screen to read a drawing is
  not a break.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from typing import Any

from ..model import Event, Span, SourceReport, parse_dt
from . import BaseSource


class ActivityWatchSource(BaseSource):
    name = "activitywatch"

    # -- http ------------------------------------------------------------

    def _base_url(self) -> str:
        return str(self.conf.get("base_url", "http://localhost:5600")).rstrip("/")

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{self._base_url()}{path}"
        if params:
            from urllib.parse import urlencode
            url = f"{url}?{urlencode(params)}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    # -- collection ------------------------------------------------------

    def _collect(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        begins_raw = self.conf.get("data_begins", "")
        if begins_raw:
            begins = date.fromisoformat(str(begins_raw))
            if day < begins:
                return [], [], SourceReport(
                    name=self.name, available=False, mode=self.mode,
                    reason=f"day predates ActivityWatch install ({begins.isoformat()})",
                    detail="backfill this day from calendar, mail and CAD logs instead",
                )

        try:
            buckets = self._get("/api/0/buckets/")
        except urllib.error.URLError as exc:
            return [], [], SourceReport(
                name=self.name, available=False, mode=self.mode,
                reason=f"aw-server unreachable at {self._base_url()} ({exc.reason})",
                detail="is aw-qt running?",
            )

        window_bucket = _find_bucket(buckets, "currentwindow")
        afk_bucket = _find_bucket(buckets, "afkstatus")
        if not window_bucket:
            return [], [], SourceReport(
                name=self.name, available=False, mode=self.mode,
                reason="no currentwindow bucket; aw-watcher-window not running",
            )

        start, end = self.cfg.day_bounds(day)
        params = {
            "start": start.astimezone().isoformat(),
            "end": end.astimezone().isoformat(),
            "limit": -1,
        }

        raw_windows = self._get(f"/api/0/buckets/{window_bucket}/events", params)
        raw_afk = self._get(f"/api/0/buckets/{afk_bucket}/events", params) if afk_bucket else []

        events = [_to_event(e, self.name, "window") for e in raw_windows]
        events = [e for e in events if e.duration_s > 0]
        events.sort(key=lambda e: e.start)

        if not events:
            return [], [], SourceReport(
                name=self.name, available=True, mode=self.mode,
                reason="", detail="aw-server had no window events for this day",
            )

        active = self._active_intervals(raw_afk, start, end)
        spans = self._build_spans(events, active)

        # Presence runs are emitted as evidence in their own right. The AFK
        # bucket is a single unbroken bar underneath a storm of window
        # switches, which makes it the most reliable statement in the whole
        # dataset about when work was actually happening -- using it only to
        # subtract idle time and then discarding it throws that away.
        presence = [
            Event(source=self.name, kind="presence", start=s, end=e,
                  title="at the machine", app="",
                  data={"afk_watcher": bool(raw_afk)})
            for s, e in active
        ]
        events = events + presence

        if presence:
            detail = (f"{len(events) - len(presence)} window events in "
                      f"{len(presence)} presence run(s), "
                      f"{_fmt_hours(sum(e.duration_s for e in presence))} observed "
                      f"at the machine, "
                      f"{_fmt_hours(sum(s.duration_s for s in spans))} focused")
        else:
            detail = (f"{len(events)} window events; NO PRESENCE DATA -- the AFK "
                      f"watcher reported nothing for this day, so idle time is "
                      f"indistinguishable from working time")

        report = self._report(spans, events, detail=detail)
        return spans, events, report

    # -- afk handling ----------------------------------------------------

    def _active_intervals(self, raw_afk: list[dict],
                          day_start: datetime,
                          day_end: datetime) -> list[tuple[datetime, datetime]]:
        """Stretches where the user was demonstrably present.

        Presence is only ever claimed inside the window the AFK watcher was
        actually observing. That distinction is the whole point: on the day
        ActivityWatch is installed the watcher has nothing to say about the
        morning, and treating "no AFK events" as "not away, therefore present"
        would have claimed 22 hours at the machine on this repo's own first
        day. Unobserved is not the same as present, and the gap between them
        is billable hours.

        Within the observed window, AFK runs shorter than `afk_absorb_s` are
        treated as still-present: you looked away, you did not stop working.
        """
        absorb = self.cfg.tunable("afk_absorb_s", 600)

        if not raw_afk:
            # No AFK watcher running at all. Claim nothing; the window events
            # are still evidence of their own, and the report says so.
            return []

        observed: list[tuple[datetime, datetime]] = []
        afk_runs: list[tuple[datetime, datetime]] = []

        for e in raw_afk:
            start = parse_dt(e["timestamp"])
            end = start + timedelta(seconds=float(e.get("duration") or 0))
            lo, hi = max(start, day_start), min(end, day_end)
            if hi <= lo:
                continue
            observed.append((lo, hi))
            if (e.get("data") or {}).get("status") == "afk":
                if (end - start).total_seconds() >= absorb:
                    afk_runs.append((lo, hi))

        observed = _merge_intervals(observed, _COVERAGE_TOLERANCE_S)
        afk_runs = _merge_intervals(afk_runs, _COVERAGE_TOLERANCE_S)
        return _merge_intervals(_subtract(observed, afk_runs), _COVERAGE_TOLERANCE_S)

    # -- span construction -----------------------------------------------

    def _build_spans(self, events: list[Event],
                     active: list[tuple[datetime, datetime]]) -> list[Span]:
        """Clip events to active time, then merge consecutive identical ones.

        "Identical" means byte-identical app and title. This is deduplication,
        not grouping: it collapses AW re-reporting the same window, and never
        decides that two different windows were the same task. That decision
        belongs to the judgement layer, which can tell that a folder and the
        file inside it are one piece of work and that two browser tabs are not.
        """
        merge_gap = self.cfg.tunable("merge_gap_s", 300)
        clipped: list[Event] = []

        if not active:
            # No presence data to clip against. A focused window is direct
            # evidence in its own right, so keep it rather than discarding the
            # day; the source report says presence was never observed.
            clipped = list(events)
        for ev in events if active else []:
            for a_start, a_end in active:
                lo, hi = max(ev.start, a_start), min(ev.end, a_end)
                if hi > lo:
                    clipped.append(Event(
                        source=ev.source, kind=ev.kind, start=lo, end=hi,
                        title=ev.title, app=ev.app, data=ev.data, ref=ev.ref,
                    ))

        clipped.sort(key=lambda e: e.start)
        spans: list[Span] = []

        for ev in clipped:
            key = (ev.app.lower(), ev.title)
            if spans:
                last = spans[-1]
                same = (last.app.lower(), last.label) == key
                gap = (ev.start - last.end).total_seconds()
                if same and gap <= merge_gap:
                    last.end = max(last.end, ev.end)
                    last.event_count += 1
                    continue
            spans.append(Span(
                source=self.name,
                start=ev.start,
                end=ev.end,
                label=ev.title,
                app=ev.app,
                weight=0.6,
                event_count=1,
                data={"app": ev.app, "title": ev.title},
            ))

        # Drop slivers that survive merging; they are focus flicker, not work.
        return [s for s in spans if s.duration_s >= 5]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

#: Gaps this small between consecutive AFK records are an artefact of how the
#: watcher writes events, not evidence that it stopped watching. Observed here
#: as sub-millisecond seams (…18.261 abutting …18.262) that split one presence
#: run into two. The watcher polls on a multi-second cadence, so nothing real
#: happens inside this window.
_COVERAGE_TOLERANCE_S = 5.0


def _merge_intervals(
    intervals: list[tuple[datetime, datetime]],
    tolerance_s: float = 0.0,
) -> list[tuple[datetime, datetime]]:
    """Union of possibly-overlapping intervals, in order.

    ActivityWatch re-writes a growing event as it extends, so the same run
    arrives several times with the same start and a longer duration each time.
    Unioning collapses those to the longest.
    """
    out: list[tuple[datetime, datetime]] = []
    for start, end in sorted(intervals):
        if out and (start - out[-1][1]).total_seconds() <= tolerance_s:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def _subtract(
    base: list[tuple[datetime, datetime]],
    cut: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    """`base` minus `cut`; both must already be merged and sorted."""
    out: list[tuple[datetime, datetime]] = []
    for start, end in base:
        cursor = start
        for c_start, c_end in cut:
            if c_end <= cursor or c_start >= end:
                continue
            if c_start > cursor:
                out.append((cursor, c_start))
            cursor = max(cursor, c_end)
            if cursor >= end:
                break
        if cursor < end:
            out.append((cursor, end))
    return [(s, e) for s, e in out if e > s]


def _find_bucket(buckets: dict[str, Any], bucket_type: str) -> str | None:
    for bid, meta in buckets.items():
        if meta.get("type") == bucket_type:
            return bid
    return None


def _to_event(raw: dict[str, Any], source: str, kind: str) -> Event:
    start = parse_dt(raw["timestamp"])
    dur = timedelta(seconds=float(raw.get("duration") or 0))
    data = raw.get("data") or {}
    return Event(
        source=source,
        kind=kind,
        start=start,
        end=start + dur,
        title=str(data.get("title", "")),
        app=str(data.get("app", "")),
        data=data,
        ref=str(raw.get("id", "")),
    )


def _fmt_hours(seconds: float) -> str:
    return f"{seconds / 3600:.1f}h"
