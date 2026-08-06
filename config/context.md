# Practice context

This is the brief the `/day` skill reads before it allocates any time. It is
prose on purpose: it describes what the evidence *means*, which is a thing a
keyword list cannot do and a model can.

`config/config.toml` declares the legal ids. This file explains them. **Every
project and category id used below must exist there**, or the write will be
rejected — that is the intended guardrail, not a bug.

Everything here is placeholder. Replace it with your real practice.

---

## How to use this document

You are not pattern-matching against it. You are reading a description of a
working life and using it to interpret ambiguous evidence. When the evidence
is genuinely ambiguous, the entries below tell you where to go looking — a
folder to list, a document to open, a recipient to check.

If something here is wrong or out of date, say so in the day's warnings. A
stale brief silently mis-bills, and you are the only one positioned to notice.

---

## Projects

### `palisades` — Palisades Residence
- **Owner:** Bob Smith · `bsmith4@gmail.com` · (415) 555-0142
- **Site:** 1180 Palisades Dr, Pacifica CA
- **Stage:** design development; permit set targeted for late September
- **Files:** `D:\Jobs\Palisades\` — plan files named `palisades_v*.plan`
- **Consultants:** Rivera Structural (`ana@riverastructural.com`), Kestrel Title 24
- **Notes:** Bob emails from a personal Gmail, so a message to `bsmith4@` with
  no project word in the subject is still almost certainly Palisades. He also
  cc's his wife Diane (`dsmith.home@gmail.com`) on permit threads.

### `millvalley` — Mill Valley Remodel
- **Owner:** Chidi Okonkwo · `c.okonkwo@northbaydental.com`
- **Site:** 42 Ridgewood Ave, Mill Valley CA
- **Stage:** construction administration — expect RFIs, submittals, site visits
- **Files:** `D:\Jobs\MillValley\` — plan files `mv_remodel_*.plan`
- **Contractor:** Hollis Building Co (`jobs@hollisbuild.com`) — most CA email
  traffic is with them, not the owner.
- **Notes:** Chidi writes from a work domain that has nothing to do with
  architecture. Recipient domain is a poor signal here; subject line is better.

### `cedar` — Cedar St. ADU
- **Owner:** Priya Batra · `priya.batra@gmail.com`
- **Site:** 88 Cedar St, San Rafael CA
- **Stage:** schematic design
- **Files:** `D:\Jobs\CedarADU\`
- **Notes:** "ADU" alone is a weak signal — other jobs may become ADUs. Prefer
  the address, the owner's name, or the folder the file sits in.

### `internal` — Internal / Practice
Running the business rather than doing project work: invoicing, bookkeeping,
software setup, marketing, the website, this time tracker itself, professional
reading not tied to a live job. Not billable to any client.

### `unassigned`
The honest answer when evidence does not identify a project. Use it freely.
Guessing a project to avoid `unassigned` puts hours on a client's invoice that
do not belong there, which is the worst thing this system can do.

---

## Categories of work

### `cad` — CAD / Modeling
Chief Architect (`chiefarchitect.exe`), Vectorworks, SketchUp, AutoCAD, Revit.
The plan filename in the window title is usually the strongest project signal
available anywhere in the system — better than a calendar title, better than a
recipient.

### `drafting` — Drafting / Docs
Producing documents rather than geometry: Bluebeam and Acrobat markup, Word
specifications and reports, schedule spreadsheets, permit paperwork.

### `meeting` — Meetings
Google Meet, Zoom, Teams, phone calls, in-person. Comes from Google Calendar
and Microsoft Calendar, corroborated by window focus. Meetings frequently run
past their scheduled end — trust observed activity over the scheduled block.

### `email` — Email / Correspondence
Writing and reading project mail, in Gmail's web UI, Outlook or Thunderbird.
Note that reading mail leaves a browser window title and no sent record, so
sent mail undercounts email time; the window evidence is what catches it.

### `research` — Research / Code Review
Building code and zoning lookups, product and manufacturer research, precedent
study, standards. Usually a browser, which makes it hard to distinguish from
`admin` — the page titles are what separate them.

### `site` — Site Visit / Field
Being at a job site. Leaves almost no digital trace beyond a calendar entry and
a gap in window activity — that combination *is* the evidence. A calendar site
visit with no window activity during it is a strong, not weak, signal.

### `admin` — Admin / Business
QuickBooks, invoicing, bookkeeping, insurance, licensing, email that is about
running the practice rather than a project. Not billable.

### `break` — Break / Personal
Lunch, personal browsing, anything not work. Not billable. Do not stretch
blocks over it to make the timeline look continuous.

### `unknown` — Unattributed
Observed activity you cannot categorise. Better than a wrong category.

---

## How I work

- Roughly 8:30 to 18:00, Pacific. Deep CAD work happens in the morning;
  afternoons skew toward email, calls and coordination.
- I keep many windows open and alt-tab constantly. **A window change is very
  often not a task change** — expect a real half-hour of CAD to arrive as
  dozens of sub-minute focus events with Explorer and a browser interleaved.
  Reconstructing the task from that noise is the main thing I need from you.
- File Explorer, Everything, the Start menu and alt-tab are how I get *to*
  work; they are almost never work themselves. They belong to whatever they
  were used to reach.
- I frequently open a drawing PDF or a spec while modelling. That is still the
  same project, usually still the same task.
- Chief Architect runs on a separate machine, so its evidence is currently
  synthetic. Never bill from it.

---

## Where to look when attribution is unclear

You have full filesystem access. Use it — this is the part a rule engine
cannot do, and the reason the judgement layer exists.

- **A document title with no project in it.** Find the file (`es.exe` is a
  fast Everything search) and look at the folder it lives in. `D:\Jobs\<job>\`
  answers it outright. A file under `D:\Jobs\MillValley\` is `millvalley`,
  whatever the file happens to be called.
- **A file whose folder is ambiguous too.** Open it. A spec or letter names
  the client, the address or the job number in its first page.
- **An email with an opaque subject.** Check the recipient against the owner
  and consultant addresses above. `jobs@hollisbuild.com` means `millvalley`
  even when the subject says only "Re: submittal 4".
- **A calendar event titled with initials or a first name.** Match it against
  the owners and consultants above.
- **A browser stretch you cannot place.** Look at what surrounds it. Research
  in the middle of a Palisades CAD session is Palisades research. Research
  that starts the day and leads into nothing may genuinely be `unassigned`.

Investigate when it changes the answer. Do not open files to confirm something
three other signals already agree on.

---

## Standing corrections

Add lines here when I tell you that you got something wrong, so the correction
survives to the next run. This section is the memory of the judgement layer.

- **Close small gaps; keep the day continuous.** Do not leave the timeline
  pockmarked with two- and five-minute holes between blocks. If consecutive
  blocks are separated by less than `block_expand_gap_s` (10 minutes), expand
  them to meet — extend the earlier block, or split the difference if the gap
  straddles a clear change of task. This is an approximate account of where the
  day went, and sub-10-minute precision is false precision. A gap longer than
  that is a real break and stays unallocated. This does **not** license
  inventing time outside observed presence, or bridging a long unobserved
  stretch: "do not fill silence" still governs anything bigger than the
  threshold.
