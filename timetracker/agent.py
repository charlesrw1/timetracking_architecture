"""CLI surface for the judgement layer.

The /day skill drives these subcommands from inside Claude Code, which is how
Gmail and Google Calendar reach the pipeline at all: Python cannot call the
user's MCP servers, but the agent can, and it drops the payloads here.

    py -m timetracker.agent context                  the practice brief + ids
    py -m timetracker.agent inbox   <day> <source> <file.json>
    py -m timetracker.agent bundle  <day>            gather + compact evidence
    py -m timetracker.agent write   <day> <file.json>  commit the agent's day
    py -m timetracker.agent status  [--from --to]    what still needs work

There is deliberately no `baseline` command and no rule engine behind it. This
package gathers evidence, compacts it without interpreting it, and validates
what comes back; every decision about what an activity *was* is made by the
agent reading config/context.md.

`write` is where that trust is bounded. An agent asked to allocate a day will
occasionally hallucinate an hour, invent a project id, or overlap two blocks;
none of those should be able to reach a billing record silently. Validation
errors reject the write outright, warnings are attached for the dashboard.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import enable_utf8_stdout
from .collect import collect_day
from .compact import render_evidence
from .config import load_config
from .model import Block, Provenance, ResolvedDay, parse_day, parse_dt, overlap_s
from .store import Store


# ---------------------------------------------------------------------------
# context
# ---------------------------------------------------------------------------

def cmd_context(args) -> int:
    """Print the brief and the ids a write will be validated against."""
    cfg = load_config()
    text = cfg.context()

    if not text.strip():
        print(f"NO CONTEXT DOCUMENT at {cfg.context_path}", file=sys.stderr)
        print("Attribution without one is guesswork. Create it before resolving "
              "days; config.toml declares ids but never says what they mean.",
              file=sys.stderr)
        return 1

    print(text)
    print()
    print("---")
    print()
    print("## Ids a write will be validated against")
    print()
    print("Categories: " + ", ".join(cfg.category_ids()))
    print("Projects:   " + ", ".join(cfg.project_ids()))
    print()
    print("## Tunables")
    print()
    for key, value in sorted(cfg.tunables.items()):
        print(f"- {key} = {value:g}")
    print(f"- max_day_hours = {cfg.max_day_hours:g}")
    print(f"- work day = {cfg.work_day_start:%H:%M}-{cfg.work_day_end:%H:%M} "
          f"({cfg.timezone_name})")
    return 0


# ---------------------------------------------------------------------------
# inbox
# ---------------------------------------------------------------------------

def cmd_inbox(args) -> int:
    cfg = load_config()
    store = Store(cfg)
    day = parse_day(args.day)

    payload = json.loads(Path(args.file).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SystemExit("inbox payload must be a JSON object")

    path = store.save_inbox(day, args.source, payload)
    key = {"gcal": "events", "gmail": "messages"}.get(args.source, "items")
    count = len(payload.get(key) or [])
    print(f"stored {count} {args.source} record(s) -> {path.name}")
    return 0


# ---------------------------------------------------------------------------
# bundle
# ---------------------------------------------------------------------------

def cmd_bundle(args) -> int:
    cfg = load_config()
    store = Store(cfg)
    day = parse_day(args.day)

    bundle = collect_day(day, cfg, store)
    store.save_bundle(bundle)

    if args.json:
        print(json.dumps(bundle.to_dict(), indent=2))
        return 0

    print(render_evidence(bundle, cfg, raw=args.raw))
    return 0


# ---------------------------------------------------------------------------
# write
# ---------------------------------------------------------------------------

def _validate(blocks: list[dict[str, Any]], day: date, cfg) -> tuple[list[str], list[str]]:
    """Returns (errors, warnings). Errors block the write."""
    errors: list[str] = []
    warnings: list[str] = []

    day_start, day_end = cfg.day_bounds(day)
    valid_cats = set(cfg.category_ids())
    valid_projs = set(cfg.project_ids())

    parsed: list[tuple[datetime, datetime, dict]] = []

    for i, b in enumerate(blocks):
        where = f"block[{i}]"
        for field in ("start", "end"):
            if not b.get(field):
                errors.append(f"{where}: missing {field}")
        if errors:
            continue
        try:
            start, end = parse_dt(b["start"]), parse_dt(b["end"])
        except ValueError as exc:
            errors.append(f"{where}: {exc}")
            continue

        if end <= start:
            errors.append(f"{where}: end is not after start")
            continue
        if start < day_start or end > day_end:
            errors.append(
                f"{where}: {start:%H:%M}-{end:%H:%M} falls outside {day.isoformat()}"
            )
        cat = b.get("category", "unknown")
        proj = b.get("project", "unassigned")
        if cat not in valid_cats:
            errors.append(f"{where}: unknown category {cat!r}; "
                          f"valid: {sorted(valid_cats)}")
        if proj not in valid_projs:
            errors.append(f"{where}: unknown project {proj!r}; "
                          f"valid: {sorted(valid_projs)}")
        if not b.get("provenance"):
            warnings.append(f"{where} ({start:%H:%M}-{end:%H:%M}) cites no evidence")

        parsed.append((start, end, b))

    # Overlaps double-count time and would inflate an invoice.
    parsed.sort(key=lambda t: t[0])
    for (s1, e1, b1), (s2, e2, b2) in zip(parsed, parsed[1:]):
        ov = overlap_s(s1, e1, s2, e2)
        if ov > 60:
            errors.append(
                f"blocks overlap by {ov/60:.0f}m: "
                f"{s1:%H:%M}-{e1:%H:%M} and {s2:%H:%M}-{e2:%H:%M}"
            )

    total = sum((e - s).total_seconds() for s, e, _ in parsed) / 3600
    if total > cfg.max_day_hours:
        errors.append(f"total {total:.1f}h exceeds max_day_hours ({cfg.max_day_hours})")
    if total > 12:
        warnings.append(f"{total:.1f}h is a long day; confirm before invoicing")

    return errors, warnings


def cmd_write(args) -> int:
    cfg = load_config()
    store = Store(cfg)
    day = parse_day(args.day)

    payload = json.loads(Path(args.file).read_text(encoding="utf-8"))
    raw_blocks = payload.get("blocks")
    if not isinstance(raw_blocks, list):
        raise SystemExit("payload must contain a 'blocks' array")

    errors, warnings = _validate(raw_blocks, day, cfg)
    if errors:
        print(f"REJECTED: {len(errors)} validation error(s)", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    bundle = store.load_bundle(day)
    backfill = bundle.backfill if bundle else payload.get("backfill", False)
    sources = bundle.sources if bundle else []

    blocks: list[Block] = []
    for i, b in enumerate(raw_blocks):
        prov = [
            Provenance(
                source=p.get("source", "agent"),
                kind=p.get("kind", "inference"),
                detail=p.get("detail", ""),
                weight=float(p.get("weight", 0.5)),
                duration_s=float(p.get("duration_s", 0) or 0),
                event_count=int(p.get("event_count", 0) or 0),
                ref=str(p.get("ref", "")),
            )
            for p in (b.get("provenance") or [])
        ]
        start, end = parse_dt(b["start"]), parse_dt(b["end"])

        flags = list(b.get("flags") or [])
        if backfill and "backfill" not in flags:
            flags.append("backfill")
        if cfg.is_off_hours(start, end) and "off_hours" not in flags:
            flags.append("off_hours")

        confidence = float(b.get("confidence", 0.5))
        if backfill:
            confidence = min(confidence, cfg.tunable("backfill_confidence_cap", 0.6))

        blocks.append(Block(
            id=b.get("id") or f"{day.isoformat()}-a{i+1:03d}",
            start=start, end=end,
            category=b.get("category", "unknown"),
            project=b.get("project", "unassigned"),
            title=b.get("title") or _default_title(cfg, b),
            confidence=confidence,
            provenance=prov,
            notes=b.get("notes", ""),
            origin="agent",
            flags=flags,
        ))

    blocks.sort(key=lambda b: b.start)

    resolved = ResolvedDay(
        day=day,
        timezone=cfg.timezone_name,
        resolved_at=datetime.now(cfg.tz),
        blocks=blocks,
        origin="agent",
        backfill=backfill,
        sources=sources,
        summary=payload.get("summary", ""),
        warnings=list(payload.get("warnings") or []) + warnings,
    )
    path = store.save_day(resolved)

    print(f"wrote {len(blocks)} blocks, {resolved.total_hours:.2f}h -> {path.name}")
    for w in warnings:
        print(f"  warning: {w}")
    overlay = store.load_overlay(day)
    if overlay.get("ops"):
        print(f"  note: {len(overlay['ops'])} manual edit(s) still overlay this day")
    return 0


def _default_title(cfg, b: dict) -> str:
    cat = cfg.category(b.get("category", "unknown")).label
    proj_id = b.get("project", "unassigned")
    if proj_id and proj_id != "unassigned":
        return f"{cat} - {cfg.project(proj_id).label}"
    return cat


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------

def cmd_status(args) -> int:
    cfg = load_config()
    store = Store(cfg)

    if args.date_from and args.date_to:
        start, end = parse_day(args.date_from), parse_day(args.date_to)
    else:
        known = store.resolved_days()
        today = datetime.now(cfg.tz).date()
        start = known[0] if known else today
        end = today

    print(f"{'day':<12} {'origin':<10} {'hours':>6}  {'edits':>5}  state")
    for day in store.day_range(start, end):
        resolved = store.load_day(day)
        if resolved is None:
            print(f"{day.isoformat():<12} {'-':<10} {'-':>6}  {'-':>5}  not resolved")
            continue
        overlay = store.load_overlay(day)
        state = "backfill" if resolved.backfill else "observed"
        if resolved.warnings:
            state += f", {len(resolved.warnings)} warning(s)"
        print(f"{day.isoformat():<12} {resolved.origin:<10} "
              f"{resolved.total_hours:>6.2f}  {len(overlay.get('ops') or []):>5}  {state}")
    return 0


# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdout()

    parser = argparse.ArgumentParser(prog="timetracker.agent")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("context", help="the practice brief, ids and tunables")
    p.set_defaults(func=cmd_context)

    p = sub.add_parser("inbox", help="store an MCP payload for a source")
    p.add_argument("day")
    p.add_argument("source", choices=["gcal", "gmail", "zoom", "outlook"])
    p.add_argument("file")
    p.set_defaults(func=cmd_inbox)

    p = sub.add_parser("bundle", help="gather every source and compact the evidence")
    p.add_argument("day")
    p.add_argument("--json", action="store_true",
                   help="the raw bundle as JSON instead of the readable dump")
    p.add_argument("--raw", action="store_true",
                   help="also list every individual span, ungrouped")
    p.set_defaults(func=cmd_bundle)

    p = sub.add_parser("write", help="commit the agent's blocks for a day")
    p.add_argument("day")
    p.add_argument("file")
    p.set_defaults(func=cmd_write)

    p = sub.add_parser("status", help="which days are resolved, edited or missing")
    p.add_argument("--from", dest="date_from")
    p.add_argument("--to", dest="date_to")
    p.set_defaults(func=cmd_status)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
