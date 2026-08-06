"""Make a day's evidence readable without deciding what it means.

ActivityWatch emits a window event per focus change. A real half-hour of work
arrives as dozens of sub-minute slivers: on a live day here the median span is
15 seconds and two thirds are under 20. Handing that to the judgement layer as
a flat chronological list is technically complete and practically useless --
several hundred lines, no shape, and every conclusion requiring arithmetic done
by eye.

So this module compacts. The hard rule is that it compacts using **identity and
arithmetic only**:

    * it groups spans that are byte-identical in app and title
    * it cuts the timeline where the clock says there was a gap
    * it adds up seconds and counts occurrences

It contains no vocabulary. No list of "navigation apps", no browser table, no
generic-word filter, no notion that a folder called `notes` and a file called
`notes/programs.md` might be related. Each would be a judgement smuggled into the data
layer, decided once by whoever wrote the list, invisible afterwards, and wrong
for exactly the cases that matter.

What comes out is the *shape* of the noise -- this stretch, this long, these
distinct titles, this much time each, this many switches between them. Reading
that shape and deciding it was one task on the Palisades job is the judgement
layer's job, and it can do things a list cannot: open the file, look at the
folder, check who the email went to.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .config import Config
from .model import DayBundle, Event, Span

#: Titles contributing less than this share of a cluster are summarised as a
#: tail rather than listed. Purely a display budget -- the spans are still in
#: the bundle, and `--raw` prints every one.
TAIL_SHARE = 0.02
TAIL_MIN_S = 45.0


# ---------------------------------------------------------------------------
# aggregates
# ---------------------------------------------------------------------------

@dataclass
class TitleTotal:
    """One distinct app+title, and how much of a cluster it accounted for."""

    app: str
    title: str
    seconds: float = 0.0
    occurrences: int = 0
    first: datetime | None = None
    last: datetime | None = None

    def add(self, span: Span) -> None:
        self.seconds += span.duration_s
        self.occurrences += 1
        if self.first is None or span.start < self.first:
            self.first = span.start
        if self.last is None or span.end > self.last:
            self.last = span.end

    @property
    def interleaved(self) -> bool:
        """True when this title was returned to rather than done in one go.

        Note what this does *not* claim: that the returns were the same task,
        or a different one. Only that focus left and came back, which is the
        fact the judgement layer needs in order to decide.
        """
        return self.occurrences > 1

    def to_dict(self) -> dict:
        return {
            "app": self.app,
            "title": self.title,
            "seconds": round(self.seconds),
            "occurrences": self.occurrences,
            "first": self.first.isoformat(timespec="seconds") if self.first else None,
            "last": self.last.isoformat(timespec="seconds") if self.last else None,
        }


@dataclass
class FocusCluster:
    """A stretch of continuous machine use, with its titles totalled.

    A cluster is *not* a task. It is bounded only by presence and by clock
    gaps, so it may contain one task or six. Splitting it is judgement.
    """

    start: datetime
    end: datetime
    spans: list[Span] = field(default_factory=list)

    @property
    def wall_s(self) -> float:
        return (self.end - self.start).total_seconds()

    @property
    def focus_s(self) -> float:
        """Seconds actually attributed to a focused window.

        Lower than `wall_s` when the machine was in use but no window reported
        focus -- dialogs, lock screens, watching something play. Worth showing:
        it is the difference between observed and merely bracketed time.
        """
        return sum(s.duration_s for s in self.spans)

    @property
    def switches(self) -> int:
        return max(0, len(self.spans) - 1)

    @property
    def switches_per_min(self) -> float:
        minutes = self.wall_s / 60.0
        return self.switches / minutes if minutes > 0 else 0.0

    def totals(self) -> list[TitleTotal]:
        by_key: dict[tuple[str, str], TitleTotal] = {}
        for span in self.spans:
            key = (span.app, span.label)
            entry = by_key.get(key)
            if entry is None:
                entry = TitleTotal(app=span.app, title=span.label)
                by_key[key] = entry
            entry.add(span)
        return sorted(by_key.values(), key=lambda t: t.seconds, reverse=True)

    def to_dict(self) -> dict:
        return {
            "start": self.start.isoformat(timespec="seconds"),
            "end": self.end.isoformat(timespec="seconds"),
            "wall_s": round(self.wall_s),
            "focus_s": round(self.focus_s),
            "span_count": len(self.spans),
            "switches": self.switches,
            "switches_per_min": round(self.switches_per_min, 2),
            "titles": [t.to_dict() for t in self.totals()],
        }


# ---------------------------------------------------------------------------
# clustering
# ---------------------------------------------------------------------------

def presence_runs(bundle: DayBundle) -> list[Event]:
    return [e for e in bundle.events if e.kind == "presence"]


def build_clusters(spans: list[Span], presence: list[Event],
                   gap_s: float) -> list[FocusCluster]:
    """Cut window spans into clusters at presence breaks and clock gaps.

    Both cuts are content-free: one comes from the AFK watcher, the other from
    subtraction. Nothing here looks at what a title says.
    """
    windows = sorted(
        (s for s in spans if s.source == "activitywatch"),
        key=lambda s: s.start,
    )
    if not windows:
        return []

    runs = sorted(presence, key=lambda e: e.start)

    def run_index(span: Span) -> int:
        """Which presence run this span sits in; -1 when unknown."""
        for i, run in enumerate(runs):
            if span.start < run.end and span.end > run.start:
                return i
        return -1

    clusters: list[FocusCluster] = []
    current: FocusCluster | None = None
    current_run = -2

    for span in windows:
        idx = run_index(span)
        if current is not None:
            gap = (span.start - current.end).total_seconds()
            if idx == current_run and gap <= gap_s:
                current.spans.append(span)
                current.end = max(current.end, span.end)
                continue
        current = FocusCluster(start=span.start, end=span.end, spans=[span])
        clusters.append(current)
        current_run = idx

    return clusters


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

def fmt_dur(seconds: float) -> str:
    """Durations a human reads without converting. Never rounds to '0m'."""
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        m, s = divmod(seconds, 60)
        return f"{m}m{s:02d}s" if s else f"{m}m"
    h, rem = divmod(seconds, 3600)
    m = rem // 60
    return f"{h}h{m:02d}m" if m else f"{h}h"


def _clock(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def render_clusters(clusters: list[FocusCluster]) -> list[str]:
    out: list[str] = []
    for i, cluster in enumerate(clusters, 1):
        totals = cluster.totals()
        head = (
            f"### C{i}  {_clock(cluster.start)}-{_clock(cluster.end)}  "
            f"({fmt_dur(cluster.wall_s)} bracketed, "
            f"{fmt_dur(cluster.focus_s)} focused, "
            f"{len(totals)} distinct titles, "
            f"{cluster.switches} switches, "
            f"{cluster.switches_per_min:.1f}/min)"
        )
        out.append(head)

        threshold = max(TAIL_MIN_S, cluster.focus_s * TAIL_SHARE)
        shown = [t for t in totals if t.seconds >= threshold] or totals[:1]
        tail = [t for t in totals if t not in shown]

        for t in shown:
            share = 100 * t.seconds / cluster.focus_s if cluster.focus_s else 0
            mark = f" x{t.occurrences}" if t.interleaved else ""
            out.append(
                f"    {fmt_dur(t.seconds):>7} {share:4.0f}%{mark:<5} "
                f"[{t.app or '?'}] {t.title or '(no title)'}"
            )
        if tail:
            tail_s = sum(t.seconds for t in tail)
            tail_n = sum(t.occurrences for t in tail)
            out.append(
                f"    {fmt_dur(tail_s):>7} {100 * tail_s / cluster.focus_s if cluster.focus_s else 0:4.0f}%"
                f"      + {len(tail)} more title(s), {tail_n} visits "
                f"(use --raw to see them)"
            )
        out.append("")
    return out


def render_evidence(bundle: DayBundle, cfg: Config, raw: bool = False) -> str:
    """The evidence dump the /day skill reads."""
    lines: list[str] = []
    day = bundle.day.isoformat()
    lines.append(
        f"# Evidence for {day}"
        + ("  [BACKFILL: no live activity data]" if bundle.backfill else "")
    )
    lines.append("")

    # -- sources ---------------------------------------------------------
    lines.append("## Sources")
    for r in bundle.sources:
        if r.available:
            tag = "STUB" if r.mode == "stub" else "ok"
            lines.append(f"- {r.name} [{tag}]: {r.span_count} spans. {r.detail}")
        else:
            lines.append(f"- {r.name} [UNAVAILABLE]: {r.reason}")
    lines.append("")

    if bundle.notes:
        lines.append("## Notes")
        for n in bundle.notes:
            lines.append(f"- {n}")
        lines.append("")

    # -- presence --------------------------------------------------------
    runs = presence_runs(bundle)
    if runs:
        total = sum(e.duration_s for e in runs)
        lines.append(
            f"## Presence — {len(runs)} run(s), {fmt_dur(total)} at the machine"
        )
        lines.append(
            "From the AFK watcher. This is the outer bracket on when work was "
            "possible; it says nothing about what the work was."
        )
        for e in runs:
            lines.append(
                f"- {_clock(e.start)}-{_clock(e.end)}  {fmt_dur(e.duration_s)}"
            )
        lines.append("")

    # -- window clusters -------------------------------------------------
    clusters = build_clusters(bundle.spans, runs, cfg.tunable("merge_gap_s", 300))
    aw_spans = [s for s in bundle.spans if s.source == "activitywatch"]
    if clusters:
        lines.append(
            f"## Window focus — {len(aw_spans)} spans grouped into "
            f"{len(clusters)} cluster(s)"
        )
        lines.append(
            "Clusters are cut at presence breaks and clock gaps only. **A "
            "cluster is not a task** — it may hold one or several, and the "
            "titles inside it are listed by total time with an x-count showing "
            "how often focus returned to each. Deciding where the real task "
            "boundaries are, and which titles belong together, is your job."
        )
        lines.append("")
        lines.extend(render_clusters(clusters))
    elif aw_spans:
        lines.append("## Window focus")
        lines.append("- spans present but no clusters built (unexpected)")
        lines.append("")

    # -- everything else -------------------------------------------------
    other = [s for s in bundle.spans if s.source != "activitywatch"]
    if other:
        lines.append(f"## Other sources — {len(other)} span(s)")
        for s in sorted(other, key=lambda s: s.start):
            extra = _describe_data(s)
            lines.append(
                f"- {_clock(s.start)}-{_clock(s.end)} [{s.source}] "
                f"{s.label or s.app} ({fmt_dur(s.duration_s)}, w={s.weight})"
                + (f"  {extra}" if extra else "")
            )
        lines.append("")

    if raw:
        lines.append(f"## Raw spans — every one of {len(bundle.spans)}")
        for s in bundle.spans:
            lines.append(
                f"- {s.start:%H:%M:%S}-{s.end:%H:%M:%S} [{s.source}] "
                f"{fmt_dur(s.duration_s):>7}  [{s.app or '?'}] {s.label}"
            )
        lines.append("")

    return "\n".join(lines)


def _describe_data(span: Span) -> str:
    """Surface the attribution-bearing fields an adapter carried through."""
    bits: list[str] = []
    for key in ("attendees", "recipients", "subjects"):
        value = span.data.get(key)
        if isinstance(value, list) and value:
            shown = ", ".join(str(v) for v in value[:3])
            more = f" +{len(value) - 3}" if len(value) > 3 else ""
            bits.append(f"{key}={shown}{more}")
    for key in ("location", "plan_file", "response_status"):
        value = span.data.get(key)
        if value:
            bits.append(f"{key}={value}")
    if span.data.get("stub") or span.data.get("synthetic"):
        bits.append("SYNTHETIC")
    return "  ".join(bits)
