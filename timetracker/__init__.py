"""TimeTracker: layered time attribution for a solo architecture practice.

    data layer       source adapters normalise ActivityWatch, calendar, mail,
                     Chief Architect logs into Events and Spans (sources/)
    judgement layer  the /day Claude Code skill. It reads config/context.md
                     -- a prose brief describing the practice -- alongside the
                     compacted evidence, investigates what it cannot place,
                     and writes categorised, project-attributed Blocks. There
                     is no rule engine here on purpose (compact.py explains
                     why); Python gathers, compacts and validates only
    visual layer     dashboard server + web UI, with non-destructive manual
                     edits stored as overlay ops (server.py, overlay.py)
"""

__version__ = "0.1.0"

import sys

from .model import Block, DayBundle, Event, Provenance, ResolvedDay, Span, SourceReport
from .config import Config, load_config
from .store import Store


def enable_utf8_stdout() -> None:
    """Make stdout survive window titles.

    Real window titles carry emoji, box-drawing and spinner glyphs (Claude
    Code's own title contributes U+2733). On Windows the console defaults to
    cp1252, so printing the evidence dump raised UnicodeEncodeError and took
    down `agent bundle` -- the first thing /day runs. Replacing unencodable
    glyphs is right here: a mangled character in a title is cosmetic, a crash
    costs the user their day.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


__all__ = [
    "Block",
    "DayBundle",
    "Event",
    "Provenance",
    "ResolvedDay",
    "Span",
    "SourceReport",
    "Config",
    "load_config",
    "Store",
    "enable_utf8_stdout",
]
