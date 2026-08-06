"""Data layer entry point: gather every source into one day bundle.

    py -m timetracker.collect 2026-08-05
    py -m timetracker.collect --from 2026-07-01 --to 2026-07-31

The bundle is the judgement layer's input. It records what each source
contributed *and what it could not*, because the judgement layer's most common
mistake would be reading an empty source as an empty day.

Nothing here interprets. Adapters observe and hand over what they saw; see
compact.py for why the interpretation is deliberately kept out of Python.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime

from . import enable_utf8_stdout
from .config import load_config
from .model import DayBundle, parse_day
from .sources import build_sources
from .store import Store


def collect_day(day: date, cfg=None, store: Store | None = None) -> DayBundle:
    cfg = cfg or load_config()
    store = store or Store(cfg)

    spans, events, reports = [], [], []
    for source in build_sources(cfg, store):
        s, e, report = source.collect(day)
        spans.extend(s)
        events.extend(e)
        reports.append(report)

    # Normalise to the configured zone before anything downstream sees these.
    # ActivityWatch reports UTC, calendar reports the event's own zone, stubs
    # report local -- mixing them makes every timeline render nonsense even
    # though the underlying instants are correct.
    for s in spans:
        s.start = s.start.astimezone(cfg.tz)
        s.end = s.end.astimezone(cfg.tz)
    for e in events:
        e.start = e.start.astimezone(cfg.tz)
        e.end = e.end.astimezone(cfg.tz)

    spans.sort(key=lambda s: s.start)
    events.sort(key=lambda e: e.start)

    # "Backfill" means no live observation of the screen existed for this day,
    # only inferred sources. It caps how confident the agent may be.
    aw = next((r for r in reports if r.name == "activitywatch"), None)
    backfill = not (aw and aw.available and aw.span_count > 0)

    notes: list[str] = []
    if backfill:
        reason = aw.reason if aw and aw.reason else "no ActivityWatch spans"
        notes.append(
            f"BACKFILL DAY: {reason}. Time here is inferred from calendar, mail "
            f"and logs -- treat totals as an estimate to be confirmed, not a record."
        )
    for r in reports:
        if not r.available:
            notes.append(f"source '{r.name}' unavailable: {r.reason}")
        elif r.mode == "stub" and r.span_count:
            notes.append(f"source '{r.name}' supplied SYNTHETIC data: {r.detail}")

    return DayBundle(
        day=day,
        timezone=cfg.timezone_name,
        generated_at=datetime.now(cfg.tz),
        sources=reports,
        spans=spans,
        events=events,
        backfill=backfill,
        notes=notes,
    )


def collect_range(start: date, end: date, cfg=None, store: Store | None = None) -> list[DayBundle]:
    cfg = cfg or load_config()
    store = store or Store(cfg)
    out = []
    for day in store.day_range(start, end):
        bundle = collect_day(day, cfg, store)
        store.save_bundle(bundle)
        out.append(bundle)
    return out


# ---------------------------------------------------------------------------

def _add_range_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("day", nargs="?", help="single day, YYYY-MM-DD (default: today)")
    parser.add_argument("--from", dest="date_from", help="range start, YYYY-MM-DD")
    parser.add_argument("--to", dest="date_to", help="range end, YYYY-MM-DD (inclusive)")


def resolve_range_args(args, cfg) -> tuple[date, date]:
    """Turn CLI args into an inclusive date range."""
    if args.date_from or args.date_to:
        if not (args.date_from and args.date_to):
            raise SystemExit("--from and --to must be given together")
        start, end = parse_day(args.date_from), parse_day(args.date_to)
        if end < start:
            raise SystemExit("--to is before --from")
        return start, end
    day = parse_day(args.day) if args.day else datetime.now(cfg.tz).date()
    return day, day


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="timetracker.collect",
        description="Gather all sources for a day or range into data/bundles/.",
    )
    _add_range_args(parser)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    enable_utf8_stdout()
    cfg = load_config()
    store = Store(cfg)
    start, end = resolve_range_args(args, cfg)

    for day in store.day_range(start, end):
        bundle = collect_day(day, cfg, store)
        path = store.save_bundle(bundle)
        if args.quiet:
            continue

        tag = " [BACKFILL]" if bundle.backfill else ""
        print(f"\n{day.isoformat()}{tag}")
        for r in bundle.sources:
            if r.available:
                mark = "stub" if r.mode == "stub" else "ok"
                extra = f"  {r.detail}" if r.detail else ""
                print(f"  [{mark:>4}] {r.name:<16} {r.span_count:>3} spans{extra}")
            else:
                print(f"  [ -- ] {r.name:<16} {r.reason}")
        total = sum(s.duration_s for s in bundle.spans) / 3600
        print(f"  -> {len(bundle.spans)} spans, {total:.1f}h of raw evidence")
        print(f"  -> {path.relative_to(path.parent.parent.parent)}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
