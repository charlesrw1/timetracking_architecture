"""The manual edit layer.

User corrections are stored as an ordered list of *ops*, never as edited
blocks. The estimate in data/days/ stays pristine; the overlay in
data/overlays/ is replayed on top of it every time the day is read.

That separation buys three things worth the indirection:

    re-running the agent cannot destroy a correction
    every edit is attributable and reversible, one op at a time
    the difference between "what the machine thought" and "what actually
    happened" stays visible, which is the only way to tell whether the
    heuristics are getting better

An op that targets a block id which no longer exists (because the estimate was
re-resolved and the day segmented differently) is skipped and reported rather
than silently dropped, so the user finds out their correction went stale.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from typing import Any

from .config import Config
from .model import Block, Provenance, ResolvedDay, parse_dt

#: Every op kind this module understands.
OP_KINDS = {
    "set_category", "set_project", "set_title", "set_notes",
    "set_times", "split", "merge", "delete", "create",
}


class OverlayResult:
    """Blocks after replay, plus what happened during it."""

    def __init__(self, blocks: list[Block], applied: int,
                 stale: list[dict[str, Any]], errors: list[str]):
        self.blocks = blocks
        self.applied = applied
        self.stale = stale
        self.errors = errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "stale": self.stale,
            "errors": self.errors,
        }


def apply_overlay(resolved: ResolvedDay, overlay: dict[str, Any],
                  cfg: Config) -> OverlayResult:
    """Replay overlay ops over a resolved day's blocks."""
    blocks: list[Block] = [b.copy() for b in resolved.blocks]
    ops = overlay.get("ops") or []

    applied = 0
    stale: list[dict[str, Any]] = []
    errors: list[str] = []

    for op in ops:
        kind = op.get("op") or op.get("kind")
        if kind not in OP_KINDS:
            errors.append(f"unknown op kind: {kind!r}")
            continue
        try:
            blocks, ok = _apply_one(blocks, kind, op, cfg)
        except Exception as exc:
            errors.append(f"{kind}: {type(exc).__name__}: {exc}")
            continue
        if ok:
            applied += 1
        else:
            stale.append({"op": kind, "seq": op.get("seq"),
                          "target": op.get("block_id") or op.get("block_ids"),
                          "reason": "target block no longer exists"})

    blocks.sort(key=lambda b: b.start)
    return OverlayResult(blocks, applied, stale, errors)


# ---------------------------------------------------------------------------

def _find(blocks: list[Block], block_id: str) -> Block | None:
    return next((b for b in blocks if b.id == block_id), None)


def _touch(block: Block, note: str) -> None:
    """Mark a block as user-modified and record why."""
    block.origin = "manual"
    block.confidence = 1.0          # the user said so; that is the ground truth
    if "edited" not in block.flags:
        block.flags.append("edited")
    block.provenance.append(Provenance(
        source="manual", kind="manual", detail=note, weight=1.0,
    ))


def _apply_one(blocks: list[Block], kind: str, op: dict[str, Any],
               cfg: Config) -> tuple[list[Block], bool]:
    if kind == "create":
        return _op_create(blocks, op, cfg), True

    if kind == "merge":
        return _op_merge(blocks, op, cfg)

    block_id = op.get("block_id")
    target = _find(blocks, block_id) if block_id else None
    if target is None:
        return blocks, False

    if kind == "set_category":
        value = op["category"]
        old = cfg.category(target.category).label
        target.category = value
        _touch(target, f"category changed from {old} to {cfg.category(value).label}")
        _retitle(target, cfg)

    elif kind == "set_project":
        value = op["project"]
        old = cfg.project(target.project).label
        target.project = value
        _touch(target, f"project changed from {old} to {cfg.project(value).label}")
        _retitle(target, cfg)

    elif kind == "set_title":
        target.title = str(op.get("title", ""))
        _touch(target, "title set by hand")

    elif kind == "set_notes":
        target.notes = str(op.get("notes", ""))
        # A note is an annotation, not a correction: it should not relabel the
        # block as manually resolved or inflate its confidence.
        if "annotated" not in target.flags:
            target.flags.append("annotated")

    elif kind == "set_times":
        return _op_set_times(blocks, target, op), True

    elif kind == "split":
        return _op_split(blocks, target, op, cfg)

    elif kind == "delete":
        blocks = [b for b in blocks if b.id != target.id]

    return blocks, True


def _retitle(block: Block, cfg: Config) -> None:
    """Keep the display title in step with category/project unless hand-set."""
    if "title_locked" in block.flags:
        return
    cat = cfg.category(block.category).label
    if block.project and block.project != "unassigned":
        block.title = f"{cat} - {cfg.project(block.project).label}"
    else:
        block.title = cat


def _op_set_times(blocks: list[Block], target: Block,
                  op: dict[str, Any]) -> list[Block]:
    start = parse_dt(op["start"]) if op.get("start") else target.start
    end = parse_dt(op["end"]) if op.get("end") else target.end
    if end <= start:
        raise ValueError("end must be after start")

    old = f"{target.start:%H:%M}-{target.end:%H:%M}"
    target.start, target.end = start, end
    _touch(target, f"times adjusted from {old} to {start:%H:%M}-{end:%H:%M}")
    return blocks


def _op_split(blocks: list[Block], target: Block, op: dict[str, Any],
              cfg: Config) -> tuple[list[Block], bool]:
    at = parse_dt(op["at"])
    if not (target.start < at < target.end):
        raise ValueError(f"split point {at:%H:%M} is outside the block")

    left = target.copy()
    right = target.copy()
    left.id = f"{target.id}-a"
    right.id = f"{target.id}-b"
    left.end = at
    right.start = at

    # The second half is the part the user is usually reclassifying, so let
    # the op carry an optional category/project for it directly.
    if op.get("category"):
        right.category = op["category"]
        _retitle(right, cfg)
    if op.get("project"):
        right.project = op["project"]
        _retitle(right, cfg)

    _touch(left, f"split at {at:%H:%M}")
    _touch(right, f"split at {at:%H:%M}")

    idx = blocks.index(target)
    blocks[idx:idx + 1] = [left, right]
    return blocks, True


def _op_merge(blocks: list[Block], op: dict[str, Any],
              cfg: Config) -> tuple[list[Block], bool]:
    ids = op.get("block_ids") or []
    targets = [b for b in blocks if b.id in ids]
    if len(targets) < 2:
        return blocks, False

    targets.sort(key=lambda b: b.start)
    first = targets[0]
    merged = first.copy()
    merged.start = min(b.start for b in targets)
    merged.end = max(b.end for b in targets)
    merged.category = op.get("category") or first.category
    merged.project = op.get("project") or first.project

    # Keep every contributing block's evidence, so the hover still explains
    # where the merged stretch came from.
    merged.provenance = [p for b in targets for p in b.provenance]
    merged.notes = " | ".join(n for n in (b.notes for b in targets) if n)

    _retitle(merged, cfg)
    _touch(merged, f"merged {len(targets)} blocks")

    keep = [b for b in blocks if b.id not in ids]
    keep.append(merged)
    return keep, True


def new_block_id() -> str:
    """A fresh id for a hand-created block, minted once when the op is written."""
    return f"manual-{uuid.uuid4().hex[:8]}"


def _replayed_id(op: dict[str, Any]) -> str:
    """A stable id for a create op that was written without one.

    Ops are replayed on every read of the day, so a random id here would be a
    different id each time: the block the user is looking at would not exist by
    the time they edited it, and every follow-up op against it would go stale.
    Derive it from the op's own content instead, which does not change.
    """
    seed = f"{op.get('seq')}|{op.get('at')}|{op.get('start')}|{op.get('end')}"
    return f"manual-{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:8]}"


def _op_create(blocks: list[Block], op: dict[str, Any], cfg: Config) -> list[Block]:
    start = parse_dt(op["start"])
    end = parse_dt(op["end"])
    if end <= start:
        raise ValueError("end must be after start")

    block = Block(
        id=op.get("block_id") or _replayed_id(op),
        start=start,
        end=end,
        category=op.get("category", "unknown"),
        project=op.get("project", "unassigned"),
        notes=op.get("notes", ""),
        confidence=1.0,
        origin="manual",
        flags=["manual"],
        provenance=[Provenance(
            source="manual", kind="manual",
            detail=op.get("reason") or "block added by hand", weight=1.0,
        )],
    )
    if op.get("title"):
        block.title = op["title"]
        block.flags.append("title_locked")
    else:
        _retitle(block, cfg)

    blocks.append(block)
    return blocks


# ---------------------------------------------------------------------------

def effective_day(resolved: ResolvedDay, overlay: dict[str, Any],
                  cfg: Config) -> tuple[ResolvedDay, OverlayResult]:
    """The day as the user should see it: estimate plus their corrections."""
    result = apply_overlay(resolved, overlay, cfg)

    merged = ResolvedDay(
        day=resolved.day,
        timezone=resolved.timezone,
        resolved_at=resolved.resolved_at,
        blocks=result.blocks,
        origin=resolved.origin,
        backfill=resolved.backfill,
        sources=resolved.sources,
        warnings=list(resolved.warnings),
    )
    for entry in result.stale:
        merged.warnings.append(
            f"stale edit skipped ({entry['op']} on {entry['target']}): "
            f"the day was re-resolved and that block no longer exists"
        )
    merged.warnings.extend(result.errors)
    return merged, result


def validate_op(op: dict[str, Any], cfg: Config) -> str | None:
    """Return an error message if an op is malformed, else None."""
    kind = op.get("op") or op.get("kind")
    if kind not in OP_KINDS:
        return f"unknown op kind: {kind!r}"

    if kind in ("set_category",) and op.get("category") not in cfg.category_ids():
        return f"unknown category: {op.get('category')!r}"
    if kind in ("set_project",) and op.get("project") not in cfg.project_ids():
        return f"unknown project: {op.get('project')!r}"

    if kind == "create":
        for field in ("start", "end"):
            if not op.get(field):
                return f"create requires {field}"
    if kind == "merge" and len(op.get("block_ids") or []) < 2:
        return "merge requires at least two block_ids"
    if kind == "split" and not op.get("at"):
        return "split requires 'at'"
    if kind not in ("create", "merge") and not op.get("block_id"):
        return f"{kind} requires block_id"
    return None
