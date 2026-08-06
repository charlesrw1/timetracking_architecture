"""Gmail sent-mail adapter (MCP-fed).

Sent mail is a *point* signal, not an interval: the API tells you a message
left at 14:32, never that you spent 20 minutes writing it. This adapter
therefore emits short nominal spans around each send and keeps their weight
low, so on a normal day they colour the surrounding activity rather than
inventing time. Clustered sends collapse into one correspondence block instead
of littering the timeline with slivers.

On backfilled days these become the main evidence that you were at the desk at
all -- which is exactly why they must not be allowed to look more certain than
they are.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from ..model import Event, Span, SourceReport, parse_dt
from .mcp_base import McpInboxSource


class GmailSource(McpInboxSource):
    name = "gmail"
    payload_key = "messages"

    def _collect(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        payload = self._load_payload(day)
        if payload is None:
            return [], [], self._missing_report(day)

        records = payload.get(self.payload_key) or []
        nominal = self.cfg.tunable("email_nominal_s", 300)
        cluster_gap = self.cfg.tunable("merge_gap_s", 300)

        events: list[Event] = []
        for rec in records:
            sent = _sent_at(rec, self.cfg)
            if sent is None:
                continue
            subject = str(rec.get("subject") or "(no subject)")
            recipients = _recipients(rec)
            events.append(Event(
                source=self.name,
                kind="sent",
                start=sent,
                end=sent + timedelta(seconds=nominal),
                title=subject,
                data={"to": recipients, "thread_id": rec.get("thread_id") or rec.get("threadId", "")},
                ref=str(rec.get("id") or rec.get("message_id") or ""),
            ))

        events.sort(key=lambda e: e.start)
        spans = self._cluster(events, cluster_gap)

        return spans, events, self._report(
            spans, events,
            detail=f"{len(events)} sent message(s) in {len(spans)} correspondence block(s)",
        )

    def _cluster(self, events: list[Event], cluster_gap: float) -> list[Span]:
        """Group sends that land close together into one block."""
        spans: list[Span] = []
        for ev in events:
            subjects = [ev.title]
            recipients = list(ev.data.get("to") or [])

            if spans:
                last = spans[-1]
                if (ev.start - last.end).total_seconds() <= cluster_gap:
                    last.end = max(last.end, ev.end)
                    last.event_count += 1
                    last.data["subjects"].append(ev.title)
                    for r in recipients:
                        if r not in last.data["recipients"]:
                            last.data["recipients"].append(r)
                    last.label = _cluster_label(last.data["subjects"])
                    continue

            spans.append(Span(
                source=self.name,
                start=ev.start,
                end=ev.end,
                label=ev.title,
                weight=0.45,
                event_count=1,
                data={"subjects": subjects, "recipients": recipients},
            ))
        return spans


# ---------------------------------------------------------------------------

def _sent_at(rec: dict[str, Any], cfg):
    raw = (rec.get("date") or rec.get("sent_at") or rec.get("internalDate")
           or rec.get("timestamp"))
    if raw is None:
        return None
    # Gmail's internalDate is epoch milliseconds.
    if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.isdigit()):
        from datetime import datetime, timezone
        ms = float(raw)
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).astimezone(cfg.tz)
    try:
        return parse_dt(str(raw)).astimezone(cfg.tz)
    except ValueError:
        try:
            from email.utils import parsedate_to_datetime
            return parsedate_to_datetime(str(raw)).astimezone(cfg.tz)
        except (TypeError, ValueError):
            return None


def _recipients(rec: dict[str, Any]) -> list[str]:
    # `toRecipients` is what the Gmail MCP actually returns; the others are
    # what the raw API and hand-written payloads use.
    raw = (rec.get("toRecipients") or rec.get("to")
           or rec.get("recipients") or [])
    if isinstance(raw, str):
        return [p.strip() for p in raw.split(",") if p.strip()]
    out: list[str] = []
    for r in raw if isinstance(raw, list) else []:
        if isinstance(r, str):
            out.append(r)
        elif isinstance(r, dict):
            v = r.get("email") or r.get("address")
            if v:
                out.append(str(v))
    return out


def _cluster_label(subjects: list[str]) -> str:
    if len(subjects) == 1:
        return subjects[0]
    return f"{subjects[0]} (+{len(subjects) - 1} more)"
