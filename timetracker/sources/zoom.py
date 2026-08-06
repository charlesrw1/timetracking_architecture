"""Zoom / Google Meet adapter -- STUB.

No Zoom client or local Zoom data was found on this machine, so there is
nothing to parse. Meetings currently reach the system through two other paths
that are already wired:

    calendar events        -> the gcal adapter (with attendees and titles)
    meet.google.com tabs   -> ActivityWatch window titles, via config rules

This adapter reports available=True with no spans, which is the honest answer:
it looked, and it has nothing of its own to add. It deliberately does not
fabricate meetings the way the Chief Architect stub fabricates CAD sessions,
because calendar already covers this ground and duplicate meeting evidence
would double-count time.

To go live: Zoom's cloud API exposes /report/users/{id}/meetings with real
join and leave times, which beats calendar (it knows when you actually joined
and when the meeting really ended). That needs a Zoom OAuth app.
"""

from __future__ import annotations

from datetime import date

from ..model import Event, Span, SourceReport
from . import BaseSource


class ZoomSource(BaseSource):
    name = "zoom"

    def _collect(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        if self.mode == "live":
            return [], [], SourceReport(
                name=self.name, available=False, mode="live",
                reason="Zoom API integration not implemented",
                detail="needs a Zoom OAuth app; /report/users/me/meetings gives real join/leave times",
            )

        return [], [], SourceReport(
            name=self.name,
            available=True,
            mode="stub",
            detail=str(self.conf.get(
                "note",
                "no Zoom client on this machine; meetings come from calendar "
                "and from meet.google.com window titles",
            )),
        )
