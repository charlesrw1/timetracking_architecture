"""Microsoft / Outlook adapter -- STUB, disabled by default.

Local Outlook data does exist on this machine, but reading it properly means
either the Microsoft Graph API (an Entra app registration plus consent) or
parsing the OST/PST store directly. Both are real projects, and neither earns
its place in an MVP whose mail signal is already covered by Gmail.

Enable in config.toml when the practice's mail actually lives in Microsoft 365.
Graph is the path to prefer: /me/mailFolders/sentitems/messages and
/me/calendarView cover both the mail and calendar sides of this source.
"""

from __future__ import annotations

from datetime import date

from ..model import Event, Span, SourceReport
from . import BaseSource


class OutlookSource(BaseSource):
    name = "outlook"

    def _collect(self, day: date) -> tuple[list[Span], list[Event], SourceReport]:
        return [], [], SourceReport(
            name=self.name,
            available=False,
            mode=self.mode,
            reason="not implemented",
            detail=str(self.conf.get(
                "note",
                "needs Microsoft Graph (mailFolders/sentitems + calendarView) "
                "or OST parsing",
            )),
        )
