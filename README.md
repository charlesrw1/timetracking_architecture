# TimeTracker

Layered time attribution for a solo architecture practice. Automatic capture,
AI allocation, manual correction.

Time is categorised two ways at once: **what kind of work** (CAD, meetings,
email, site visits) and **which project** it belonged to.

---

## The three layers

**1. Data layer** — deterministic adapters that gather evidence and never
interpret it. ActivityWatch supplies focused windows and presence; Google
Calendar and Gmail arrive via MCP; Chief Architect, Zoom and Outlook are
stubbed. Adapters carry through everything that might bear on attribution —
attendees, recipients, plan filenames — without deciding what any of it means.
Every adapter must say whether it *looked and found nothing* or *could not
look*; the difference matters enormously to the layer above.

**2. Judgement layer** — the `/day` Claude Code skill, and nothing else. It
reads `config/context.md` (a prose brief describing the practice), reads the
compacted evidence, investigates what it cannot place — opening a document to
see which job it belongs to, checking a recipient against a client list — and
writes the day's blocks.

**There is no rule engine.** No app-to-category table, no project keyword list,
no heuristic baseline. That is deliberate: deciding a window title belongs to
the Palisades job is judgement, and a substring list cannot open the file and
look. See `timetracker/compact.py` for the reasoning.

**3. Visual layer** — a local dashboard showing the day as blocks, each
hoverable to reveal exactly which sources produced it, and editable. Edits are
stored as a separate **overlay**, so re-running the estimate can never destroy
a correction.

---

## Quick start

```powershell
py -m timetracker.collect today      # gather evidence
py -m timetracker.server             # dashboard at http://127.0.0.1:8787
```

Allocating a day happens in Claude Code, because that is where the calendar and
mail MCP servers live and where the judgement happens:

```
/day 2026-08-05
/day 2026-07-01..2026-07-31
```

A day that has been collected but not resolved shows as unresolved in the
dashboard. That is honest: evidence is not an estimate.

---

## Commands

| Command | What it does |
|---|---|
| `py -m timetracker.collect <day>` | Gather every source into `data/bundles/` |
| `py -m timetracker.server` | Dashboard |
| `py -m timetracker.agent context` | The practice brief, valid ids, tunables |
| `py -m timetracker.agent bundle <day>` | Gather + print the compacted evidence |
| `py -m timetracker.agent bundle <day> --raw` | …plus every individual span |
| `py -m timetracker.agent status` | Which days are resolved, edited, missing |
| `/day <day or range>` | Resolve the day (Claude Code) |

`<day>` accepts `YYYY-MM-DD`; `collect` defaults to today.

---

## Configuration is split in two

**`config/config.toml` — identifiers and arithmetic.** Which project and
category ids are legal, what colour they render, where the day bounds fall, how
many seconds count as a gap. Nothing about what work *is*.

Its tunables come in two kinds, labelled in the file. **Enforced** values are
pure timestamp arithmetic applied by code (`afk_absorb_s`, `merge_gap_s`,
`max_day_hours`, `backfill_confidence_cap`). **Advisory** values are read by the
agent as defaults it should normally honour and may depart from with a stated
reason (`context_switch_grace_s`, `min_block_s`, `project_carry_gap_s`).

**`config/context.md` — what those ids mean.** Prose. Each project with its
owner, email, site address, where its files live and what its plan files are
called. Each category with the programs that tend to indicate it. How you work.
Where to go looking when attribution is unclear.

**This file is the highest-leverage thing in the system.** Project attribution
is only as good as what it says. Adding a job means adding an id to
`config.toml` and a paragraph to `context.md` — an id with no paragraph will be
attributed badly.

It also has a **Standing corrections** section. When the agent gets something
wrong in a way that will recur, the correction goes there and survives to the
next run. It is the only memory the judgement layer has.

---

## Backfilling history

ActivityWatch only knows about days it was running for — **2026-08-05 onward**.
Earlier days resolve from calendar, sent mail and CAD logs alone. These are
marked `BACKFILL` everywhere: banner in the dashboard, flag on each block, and a
hard confidence ceiling (`backfill_confidence_cap`, default 0.6) so an inferred
day can never look as certain as an observed one.

Run `/day` over the range — calendar and mail are the only real evidence those
days have, and both arrive through MCP.

---

## How the evidence is compacted

ActivityWatch emits a window event per focus change. On a live day here the
median span is **15 seconds** and two thirds are under 20 — a real half-hour of
work arrives as dozens of slivers with a file manager and a browser interleaved
through it. Handing that to the judgement layer as a flat list is complete and
useless.

So `compact.py` groups it — using **identity and arithmetic only**:

- spans that are byte-identical in app and title are totalled together
- the timeline is cut at presence breaks and clock gaps
- seconds are summed and visits counted

It has no vocabulary. No "navigation apps" list, no browser table, no notion
that a folder and the file inside it are related. Each of those would be a
judgement made once by whoever wrote the list, invisible afterwards, and wrong
for the cases that matter. What comes out is the *shape* of the noise — this
stretch, these titles, this much time each, this many returns to each — and
reading that shape is the agent's job.

Presence runs come from the AFK watcher and are only ever claimed inside the
window it was actually observing. Unobserved is not the same as present.

---

## What is real and what is not

| Source | State | Notes |
|---|---|---|
| ActivityWatch | **live** | Window focus + presence, from `localhost:5600` |
| Google Calendar | **live via MCP** | Fetched by `/day`; declined events ignored, all-day events kept as context only |
| Gmail (sent) | **live via MCP** | Point events given nominal duration, low weight, clustered |
| Chief Architect | **stub** | Runs on another machine. Emits *synthetic* sessions so the pipeline is testable — every block built from it is flagged `STUB` |
| Zoom / Meet | stub | No client on this machine; meetings come via calendar + `meet.google.com` window titles |
| Outlook | disabled | Needs Graph API or OST parsing |

**Stub data is fabricated.** It is labelled at every layer so it cannot be
mistaken for observed time, but do not bill from it.

---

## How editing works

Click any block to change its category, project, times or notes; split it;
or delete it. "Add a block" covers work that left no digital trace.

Edits become ops in `data/overlays/<day>.json`. The estimate in
`data/days/<day>.json` is never modified. On every read the overlay replays on
top. So:

- **Re-running `/day`** is always safe — corrections survive.
- **Undo** removes the last op.
- **Reset edits** discards the overlay and returns to the raw estimate.

If a re-run segments the day differently and an edit's target block no longer
exists, that op is reported as stale rather than silently dropped.

"Refresh evidence" in the dashboard re-gathers sources; it does not estimate,
because the dashboard has no judgement layer to estimate with.

---

## Layout

```
timetracker/
  model.py        Event / Span / Block, provenance, serialisation
  config.py       config.toml parsing
  store.py        atomic JSON storage
  collect.py      data layer entry point
  compact.py      content-free evidence compaction (and why it is content-free)
  overlay.py      manual edit ops
  report.py       rollups for day / week / project
  server.py       dashboard API
  agent.py        CLI the /day skill drives
  sources/        one adapter per source
web/              dashboard UI
config/
  config.toml     ids, colours, arithmetic
  context.md      the practice, in prose — read by /day
data/
  bundles/        gathered evidence
  inbox/          MCP payloads
  days/           the estimate
  overlays/       your corrections
.claude/skills/day/  the judgement layer
```

Zero dependencies — stdlib Python 3.11+ (`tomllib`) and vanilla JS.

---

## Notes and limitations

- The dashboard has **no authentication** and binds to loopback only. It holds
  your full working history; don't expose it.
- Window titles are captured verbatim, including document and browser tab
  names. That's what makes project attribution work, and it's also the most
  sensitive data here. It stays local; nothing is uploaded.
- `/day` is told to investigate freely — it may open documents and list folders
  to work out which job a file belongs to. Narrow that in `context.md` if you
  would rather it stayed out of your files.
- Hours are an estimate built from proxies. Treat the dashboard as a
  well-informed first draft of a timesheet, not a system of record.
