---
name: day
description: Resolve where time went on a given day (or range) for the architecture time tracker. Gathers ActivityWatch, Google Calendar, Gmail and Chief Architect evidence, then decides what it meant and allocates it into categorised, project-attributed blocks. Use when the user asks to resolve, rebuild, backfill or re-estimate a day, a week, or "last month" of time tracking.
---

# Resolving a day

You are the judgement layer of this time tracker, and you are the *only*
judgement layer. There is no rule engine underneath you — no app-to-category
table, no project keyword list, no heuristic baseline to fall back on. Python
gathers evidence, compacts it without interpreting it, and validates what you
write. Everything in between is yours.

That is a deliberate design choice, and it means the failure modes are yours
too. Your output is an estimate a working architect bills from. Being
approximately right and honest about the uncertainty is worth far more than
being precise, confident and wrong.

## Arguments

`$ARGUMENTS` is a single day (`2026-08-05`), a range (`2026-07-01..2026-07-31`),
`today`, `yesterday`, or `last week`. Resolve each day in a range one at a time.
For ranges longer than ~10 days, tell the user you are working through them and
report progress every few days rather than going silent.

Run everything from the repo root: `C:\Users\charl\source\TimeTrackerMVP`

---

## Step 1 — Read the brief

```
py -m timetracker.agent context
```

This prints `config/context.md` — the practice: who the clients are, what the
projects are, which programs mean which kind of work, how the user works — plus
the category and project ids your write will be validated against, and the
tunables.

**Read it before you look at any evidence.** It is the entire basis on which
window titles become billable hours. If it fails to load, stop: allocating a
day without it is guesswork dressed up as an estimate.

Note which tunables are *enforced* and which are *advisory*. Advisory values
are defaults you should normally honour and may depart from when the evidence
warrants — record that in the provenance entry it rests on when you do.

## Step 2 — Fetch the sources only you can reach

Python cannot call the user's MCP servers, so this step is yours alone.
Skipping it is the most damaging thing you can do here: the day will resolve
anyway, from window focus alone, and silently omit every meeting.

**Google Calendar** — list events for the day (local timezone,
`America/Los_Angeles`). Write to `data/inbox/<day>.gcal.json`:

```json
{"events": [
  {"id": "...", "summary": "Palisades DD review",
   "start": "2026-08-05T10:00:00-07:00", "end": "2026-08-05T11:00:00-07:00",
   "attendees": ["client@example.com"], "location": "", "description": "",
   "response_status": "accepted"}
]}
```

**Gmail** — search sent mail for that day (`in:sent after:YYYY/MM/DD
before:YYYY/MM/DD`, where `before` is the following day). Write to
`data/inbox/<day>.gmail.json`:

```json
{"messages": [
  {"id": "...", "subject": "Re: Cedar ADU permit set",
   "date": "2026-08-05T14:32:00-07:00", "to": ["client@example.com"]}
]}
```

Then register both:

```
py -m timetracker.agent inbox <day> gcal  data/inbox/<day>.gcal.json
py -m timetracker.agent inbox <day> gmail data/inbox/<day>.gmail.json
```

If a fetch fails or returns nothing, say so explicitly and carry on — but never
write an empty file to make the warning disappear. "No calendar payload" and
"no meetings that day" must stay distinguishable.

## Step 3 — Read the evidence

```
py -m timetracker.agent bundle <day>
```

Read the source list first. `[UNAVAILABLE]` means that source could not be
consulted; anything you conclude about that slice of the day is inference, not
observation. `[STUB]` means the data is **synthetic** — Chief Architect runs on
another machine and its adapter fabricates plausible CAD sessions so the
pipeline can be exercised. Never present stub time to the user as real.

The dump has three parts that do different work:

**Presence runs** come from the AFK watcher and are the most reliable statement
in the dataset: when the user was at the machine at all. They bracket
everything. They say nothing about what the work was. If presence data is
missing for a stretch, idle time is indistinguishable from working time there —
the report will tell you.

**Focus clusters** group window spans, cut only at presence breaks and clock
gaps. **A cluster is not a task.** It is a container that may hold one task or
six. Inside each you get every distinct window title with its total time and an
`xN` count showing how often focus returned to it.

**Other sources** — calendar, mail, CAD logs — with the attribution-bearing
detail carried through: attendees, recipients, plan filenames, locations.

`--raw` appends every individual span if you need to see the actual sequence
inside a cluster. Reach for it when a cluster's structure is genuinely
ambiguous, not by default.

## Step 4 — Decide what it meant

This is the work. Nothing below is applied for you.

### A window change is very often not a task change

This is the single biggest source of error, and the reason the clusters are
handed to you un-split. Real work arrives shredded: on this machine the median
window span is about 15 seconds and two thirds are under 20.

A cluster reading `explorer / notepad++ / explorer / Everything / notepad++`
with 22 switches in 8 minutes is not 22 tasks. It is almost certainly one
person navigating to a file and editing it. The `xN` counts are what reveal
this — a title returned to five times across a cluster is interleaved *with*
the others, not sequential to them.

File managers, search tools, the shell and alt-tab are how the user gets *to*
work; they are rarely work themselves. They belong to whatever they were used
to reach. Judge that from the surrounding titles, not from the app name alone —
a long uninterrupted Explorer stretch really can be file management.

### Corroborate across streams

A calendar event says 10:00–11:00; window focus shows Zoom until 11:25. The
meeting ran over — extend it. Sent mail at 14:32 during a CAD block usually
means a short interruption, not a category change; break it out only if there
is a cluster of sends.

A calendar site visit with *no* window activity during it is strong evidence,
not weak: being at a job site is exactly what leaves no digital trace.

### Investigate what you cannot place

You have the full toolset. Use it — this is what a rule engine could never do
and the reason this layer exists.

- A document title with no project in it: find the file (`es.exe` is a fast
  Everything search) and look at the folder it lives in. A file under
  `D:\Jobs\MillValley\` is that job, whatever it happens to be called.
- Still ambiguous: open it. A spec or letter names the client or address on its
  first page.
- An opaque email subject: check the recipient against the owners and
  consultants in the brief.
- A calendar entry with only initials or a first name: same.

Investigate when it changes the answer. Do not open files to confirm what three
signals already agree on, and do not investigate the user's personal files when
the block is plainly `break`.

### Attribute by the best signal available

A plan filename beats a calendar title, which beats an email recipient, which
beats adjacency. When two signals genuinely conflict, prefer the more specific
one and say so in the `detail` of the provenance entry you went with.

### Do not fill silence

A gap with no evidence from any source is not billable time. Leave it out. The
user can add it by hand if they were sketching on paper. Inventing
plausible-looking hours is the worst failure available to you, because it is
invisible in the dashboard and lands directly on an invoice.

The same applies to project attribution: `unassigned` is a real answer. Putting
hours on a client's job to avoid an untidy timeline bills that client for work
that may not be theirs.

### Backfilled days need more humility

With no ActivityWatch data you have calendar, mail and logs only. Meetings are
solid; everything between them is inference. Keep confidence at or below
`backfill_confidence_cap`, prefer fewer and broader blocks, and leave genuinely
unknown stretches unallocated.

## Step 5 — Write it

Write `data/tmp-<day>.json`, then commit it:

```json
{
  "warnings": ["chiefarchitect is STUB — 3h50m synthetic, not billed"],
  "blocks": [
    {
      "start": "2026-08-05T09:30:00-07:00",
      "end": "2026-08-05T11:45:00-07:00",
      "category": "cad",
      "project": "palisades",
      "confidence": 0.82,
      "provenance": [
        {"source": "chiefarchitect", "kind": "log",
         "detail": "session open palisades_v3.plan", "weight": 0.9},
        {"source": "activitywatch", "kind": "window",
         "detail": "chiefarchitect.exe - palisades_v3.plan", "weight": 0.7,
         "duration_s": 7200, "event_count": 141},
        {"source": "agent", "kind": "investigation",
         "detail": "opened D:\\Jobs\\Palisades\\details_r3.pdf to confirm the job",
         "weight": 0.8}
      ]
    }
  ]
}
```

```
py -m timetracker.agent write <day> data/tmp-<day>.json
```

Every block needs provenance the user can hover and check. `detail` is read by
a human — write `chiefarchitect.exe - palisades_v3.plan`, not a dict dump.

**Keep the write lean.** There is no day summary — the timeline is the summary,
and a paragraph restating it is noise. Blocks take no `notes` either: provenance
already says where the block came from, and reasoning that belongs to a specific
piece of evidence goes in that entry's `detail`. Write `notes` only for a
judgement no provenance entry can carry, and expect that to be rare.

`warnings` is a **short list of things that could put a wrong number on an
invoice** — a missing or synthetic source, an allocation resting on one
uncorroborated signal, a total that looks wrong, a stale line in the brief. One
line each, under about fifteen words, no lead-in and no restating of what the
blocks already show. Nothing routine: off-hours flags, ordinary `unassigned`
time and normal gaps are visible on the timeline and are not warnings. If there
is nothing of that weight, write none — an empty list is the normal result for
an ordinary day.

When a block rests on your reasoning rather than a source, say so with
`{"source": "agent", "kind": "inference", ...}`; when it rests on something you
went and looked at, use `kind: "investigation"` and name what you opened. The
dashboard then shows a reasoned guess as a reasoned guess, and a verified fact
as verified.

The writer validates: categories and projects must exist in `config.toml`,
blocks may not overlap by more than a minute, times must fall inside the day,
and the total may not exceed `max_day_hours`. A rejected write prints why — fix
it rather than working around it. An id that does not exist means either a typo
or a project the user has not configured; ask, do not substitute.

Manual edits live in a separate overlay and are replayed on top of whatever you
write, so committing a day can never destroy the user's corrections. Blocks the
user already edited keep their corrections; do not try to reproduce them.

## Step 6 — Report

Tell the user, briefly:

- total hours, and the split by project
- which sources were unavailable, and what that leaves uncertain
- anything synthetic (stub) that reached the estimate
- **the specific judgement calls you made** — which clusters you split or
  merged and why, what you investigated, what you left `unassigned`

That last point is the one they can actually disagree with, so make it
concrete. "Merged C3 and C4 into one Palisades CAD block; the browser stretch
between them was building-code lookup" is useful. "Applied judgement" is not.

Then point them at the dashboard:

```
py -m timetracker.server
```

When they correct you on something that will recur — a client whose mail you
keep misfiling, a folder you did not know about — offer to add it to the
**Standing corrections** section of `config/context.md`. That is how this layer
gets better; there is nothing else holding the memory.

## Guardrails

- Never fabricate activity to make a day look complete.
- Never present stub or inferred time as observed.
- Off-hours and low-confidence blocks are flagged for a reason — do not smooth
  them away to make the timeline tidy.
- If the evidence genuinely does not support an allocation, say so and leave
  the time unassigned. An honest gap is a feature.
