"""Aggregation for the visual layer.

Everything here reads *effective* days -- the estimate with the user's overlay
already replayed on top -- so the dashboard, the weekly view and any invoice
export all agree on the same numbers.

Rollups deliberately keep `billable_hours` separate from `hours`. A day is not
a timesheet: admin and breaks are real time that belongs on the timeline but
must not quietly reach an invoice.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from .config import Config, load_config
from .model import Block, ResolvedDay
from .overlay import effective_day
from .store import Store


def load_effective(day: date, cfg: Config, store: Store) -> ResolvedDay | None:
    """A resolved day with manual edits applied, or None if never resolved."""
    resolved = store.load_day(day)
    if resolved is None:
        return None
    overlay = store.load_overlay(day)
    merged, _ = effective_day(resolved, overlay, cfg)
    return merged


def day_payload(day: date, cfg: Config, store: Store) -> dict[str, Any]:
    """Everything the dashboard needs to render one day."""
    resolved = store.load_day(day)
    if resolved is None:
        return {
            "day": day.isoformat(),
            "resolved": False,
            "blocks": [],
            "totals": _empty_totals(),
            "warnings": [],
            "sources": [],
            "message": f"No estimate yet for {day.isoformat()}. "
                       f"Run  /day {day.isoformat()}  in Claude Code to allocate it.",
        }

    overlay = store.load_overlay(day)
    merged, result = effective_day(resolved, overlay, cfg)

    return {
        "day": day.isoformat(),
        "resolved": True,
        "timezone": merged.timezone,
        "origin": merged.origin,
        "backfill": merged.backfill,
        "resolved_at": resolved.resolved_at.isoformat(timespec="seconds"),
        "summary": merged.summary,
        "warnings": merged.warnings,
        "sources": [s.to_dict() for s in merged.sources],
        "blocks": [b.to_dict() for b in merged.blocks],
        "totals": totals_for(merged.blocks, cfg),
        "overlay": {
            "op_count": len(overlay.get("ops") or []),
            "applied": result.applied,
            "stale": result.stale,
            "errors": result.errors,
        },
        "edited_hours": round(sum(b.hours for b in merged.blocks
                                  if b.origin == "manual"), 2),
    }


# ---------------------------------------------------------------------------
# totals
# ---------------------------------------------------------------------------

def _empty_totals() -> dict[str, Any]:
    return {"hours": 0.0, "billable_hours": 0.0, "by_category": {},
            "by_project": {}, "unassigned_hours": 0.0, "low_confidence_hours": 0.0}


def totals_for(blocks: list[Block], cfg: Config) -> dict[str, Any]:
    by_category: dict[str, float] = defaultdict(float)
    by_project: dict[str, float] = defaultdict(float)
    billable = 0.0
    low_conf = 0.0
    threshold = cfg.tunable("low_confidence_below", 0.45)

    for b in blocks:
        by_category[b.category] += b.hours
        by_project[b.project] += b.hours
        if cfg.category(b.category).billable:
            billable += b.hours
        if b.confidence < threshold:
            low_conf += b.hours

    total = sum(b.hours for b in blocks)
    return {
        "hours": round(total, 2),
        "billable_hours": round(billable, 2),
        "unassigned_hours": round(by_project.get("unassigned", 0.0), 2),
        "low_confidence_hours": round(low_conf, 2),
        "by_category": {k: round(v, 2) for k, v in sorted(
            by_category.items(), key=lambda kv: -kv[1])},
        "by_project": {k: round(v, 2) for k, v in sorted(
            by_project.items(), key=lambda kv: -kv[1])},
    }


# ---------------------------------------------------------------------------
# ranges
# ---------------------------------------------------------------------------

def range_payload(start: date, end: date, cfg: Config, store: Store) -> dict[str, Any]:
    """Rollup across a date range, with a project x category matrix."""
    days: list[dict[str, Any]] = []
    all_blocks: list[Block] = []
    matrix: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    for day in store.day_range(start, end):
        merged = load_effective(day, cfg, store)
        if merged is None:
            days.append({
                "day": day.isoformat(), "resolved": False,
                "hours": 0.0, "billable_hours": 0.0,
                "backfill": False, "by_project": {}, "by_category": {},
            })
            continue

        day_totals = totals_for(merged.blocks, cfg)
        days.append({
            "day": day.isoformat(),
            "resolved": True,
            "backfill": merged.backfill,
            "hours": day_totals["hours"],
            "billable_hours": day_totals["billable_hours"],
            "by_project": day_totals["by_project"],
            "by_category": day_totals["by_category"],
            "weekday": day.strftime("%a"),
        })
        all_blocks.extend(merged.blocks)
        for b in merged.blocks:
            matrix[b.project][b.category] += b.hours

    resolved_days = [d for d in days if d["resolved"]]
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": days,
        "totals": totals_for(all_blocks, cfg),
        "matrix": {p: {c: round(h, 2) for c, h in cats.items()}
                   for p, cats in matrix.items()},
        "resolved_day_count": len(resolved_days),
        "unresolved_days": [d["day"] for d in days if not d["resolved"]],
        "daily_average": round(
            sum(d["hours"] for d in resolved_days) / len(resolved_days), 2
        ) if resolved_days else 0.0,
    }


def project_payload(project_id: str, start: date, end: date,
                    cfg: Config, store: Store) -> dict[str, Any]:
    """One project's time across a range, broken down by category and day."""
    by_category: dict[str, float] = defaultdict(float)
    by_day: dict[str, float] = defaultdict(float)
    blocks_out: list[dict[str, Any]] = []
    total = 0.0

    for day in store.day_range(start, end):
        merged = load_effective(day, cfg, store)
        if merged is None:
            continue
        for b in merged.blocks:
            if b.project != project_id:
                continue
            by_category[b.category] += b.hours
            by_day[day.isoformat()] += b.hours
            total += b.hours
            blocks_out.append({**b.to_dict(), "day": day.isoformat()})

    proj = cfg.project(project_id)
    billable = sum(h for c, h in by_category.items() if cfg.category(c).billable)

    return {
        "project": {"id": proj.id, "label": proj.label,
                    "client": proj.client, "color": proj.color},
        "start": start.isoformat(),
        "end": end.isoformat(),
        "hours": round(total, 2),
        "billable_hours": round(billable, 2),
        "by_category": {k: round(v, 2) for k, v in sorted(
            by_category.items(), key=lambda kv: -kv[1])},
        "by_day": {k: round(v, 2) for k, v in sorted(by_day.items())},
        "blocks": sorted(blocks_out, key=lambda b: b["start"]),
    }


def week_bounds(anchor: date) -> tuple[date, date]:
    """Monday-to-Sunday week containing `anchor`."""
    start = anchor - timedelta(days=anchor.weekday())
    return start, start + timedelta(days=6)


def overview_payload(cfg: Config, store: Store) -> dict[str, Any]:
    """Which days exist, so the UI can offer navigation and spot gaps."""
    days = store.resolved_days()
    return {
        "resolved_days": [d.isoformat() for d in days],
        "first": days[0].isoformat() if days else None,
        "last": days[-1].isoformat() if days else None,
        "count": len(days),
    }
