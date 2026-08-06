"""Google Calendar adapter (MCP-fed).

Calendar is the highest-trust source in the stack: a meeting on the calendar
with attendees is strong evidence that the time was spent, and the event title
usually names the project outright. It is also the main thing that makes
backfilling old days possible at all.

Trust is not blind, though. An event you declined, or one you never showed up
for, still sits on the calendar. Response status is carried through so the
judgement layer can discount it, and all-day events are demoted to context
rather than becoming 24-hour blocks.

This adapter does not decide whether an event was a meeting, a site visit or a
focus block, nor which project it belonged to. It carries the summary,
description, location and attendee list through untouched and lets the
judgement layer read them.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from ..model import Event, Span, SourceReport, parse_dt
from .mcp_base import McpInboxSource

#: Response statuses that mean the meeting probably did not happen for us.
_SKIP_STATUS = {"declined"}


class GCalSource(McpInboxSource):
    name = "gcal"
    payload_key = "events"

    def _collect(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        payload = self._load_payload(day)
        if payload is None:
            return [], [], self._missing_report(day)

        records = payload.get(self.payload_key) or []
        min_meeting = self.cfg.tunable("min_meeting_s", 300)

        spans: list[Span] = []
        events: list[Event] = []
        skipped = 0

        for rec in records:
            parsed = _parse_event(rec, self.cfg)
            if parsed is None:
                continue
            start, end, summary, all_day = parsed

            status = str(rec.get("response_status") or rec.get("responseStatus") or "").lower()
            if status in _SKIP_STATUS:
                skipped += 1
                continue

            location = str(rec.get("location") or "")
            description = str(rec.get("description") or "")
            attendees = rec.get("attendees") or []
            ref = str(rec.get("id") or rec.get("event_id") or "")

            events.append(Event(
                source=self.name, kind="event", start=start, end=end,
                title=summary, data={**rec, "all_day": all_day}, ref=ref,
            ))

            if all_day:
                # Context, not a time block. A conference or "out of office"
                # informs the day but must not claim 24 billable hours.
                continue
            if (end - start).total_seconds() < min_meeting:
                continue

            spans.append(Span(
                source=self.name,
                start=start,
                end=end,
                label=summary or "(untitled event)",
                # Attendees make an event far better evidence than a solo hold.
                weight=0.9 if attendees else 0.65,
                data={
                    "location": location,
                    "description": description,
                    "attendees": _attendee_emails(attendees),
                    "response_status": status,
                    "calendar": rec.get("calendar") or rec.get("organizer") or "",
                    "ref": ref,
                },
            ))

        detail = f"{len(spans)} timed event(s)"
        if skipped:
            detail += f", {skipped} declined and ignored"
        all_day_count = sum(1 for e in events if e.data.get("all_day"))
        if all_day_count:
            detail += f", {all_day_count} all-day kept as context only"

        return spans, events, self._report(spans, events, detail=detail)


# ---------------------------------------------------------------------------

def _parse_event(rec: dict[str, Any], cfg) -> tuple[Any, Any, str, bool] | None:
    """Normalise the several shapes a calendar event can arrive in."""
    summary = str(rec.get("summary") or rec.get("title") or "").strip()

    start_raw = rec.get("start")
    end_raw = rec.get("end")

    # Google's native shape: {"start": {"dateTime": ...}} or {"date": ...}
    all_day = False
    if isinstance(start_raw, dict):
        if start_raw.get("date") and not start_raw.get("dateTime"):
            all_day = True
            start_raw = start_raw["date"]
            end_raw = (end_raw or {}).get("date") if isinstance(end_raw, dict) else end_raw
        else:
            start_raw = start_raw.get("dateTime")
            end_raw = (end_raw or {}).get("dateTime") if isinstance(end_raw, dict) else end_raw

    if not start_raw or not end_raw:
        return None

    try:
        if all_day:
            from datetime import datetime, time
            s = datetime.combine(date.fromisoformat(str(start_raw)[:10]), time(0, 0), tzinfo=cfg.tz)
            e = datetime.combine(date.fromisoformat(str(end_raw)[:10]), time(0, 0), tzinfo=cfg.tz)
            if e <= s:
                e = s + timedelta(days=1)
        else:
            s = parse_dt(str(start_raw)).astimezone(cfg.tz)
            e = parse_dt(str(end_raw)).astimezone(cfg.tz)
    except (ValueError, TypeError):
        return None

    if e <= s:
        return None
    return s, e, summary, all_day


def _attendee_emails(attendees: Any) -> list[str]:
    out: list[str] = []
    if not isinstance(attendees, list):
        return out
    for a in attendees:
        if isinstance(a, str):
            out.append(a)
        elif isinstance(a, dict):
            email = a.get("email") or a.get("address") or a.get("displayName")
            if email:
                out.append(str(email))
    return out
