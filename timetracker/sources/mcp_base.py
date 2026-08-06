"""Base for sources whose data arrives via MCP rather than a local API.

Python cannot call the user's connected Gmail / Google Calendar MCP servers.
The /day skill does that from inside Claude Code and drops the payload into
data/inbox/<day>.<source>.json; these adapters read that file.

The consequence worth naming: a missing inbox file means "the skill has not
fetched this yet", not "there were no meetings". These adapters therefore
report available=False when the file is absent, so a day resolved without
running the skill is visibly incomplete rather than quietly wrong.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from ..model import SourceReport
from . import BaseSource


class McpInboxSource(BaseSource):
    """Reads a JSON payload deposited by the /day skill."""

    #: key in the payload holding the list of records
    payload_key: str = "items"

    def _load_payload(self, day: date) -> dict[str, Any] | None:
        if self.store is None:
            return None
        return self.store.load_inbox(day, self.name)

    def _missing_report(self, day: date) -> SourceReport:
        return SourceReport(
            name=self.name,
            available=False,
            mode=self.mode,
            reason="no MCP payload in data/inbox",
            detail=f"run: /day {day.isoformat()}  (the skill fetches this via MCP)",
        )
