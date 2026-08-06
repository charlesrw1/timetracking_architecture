+ ActivityWatch


### Overview prompt

Ok awesome now next steps. 
This is a time tracking, automated with manual edits, software for solo architecture buisness.
ActivityWatch is the base layer providing what _windows_ are being focused and at what time. 
But its augmented with additional data:
chief architect log files
zoom and google meetings times
sent emails
google and microsft calander events
etc.

its layered. theres heuristics involved.
ActivityWatch captures the focused window and time since last mouse input.
But you have a few things here. focused window might change but "task" still the same. 
Multiple streams of information.

This is where the agent intelligence layer is coming into play. When you run the script for a specific day, then you have to build up the data and the agent makes choices/decesisons. 

The goal is to build up an estimate for where time when during that day. 

You want to categorize time in 2 ways: what category (CAD, meetings, email, etc.) and also project (theres different architecture projects). 

So 3 layers sort of:
1. data layer, tools, MCP, ActivityWatch
2. judgement layer: AI ingests data from determinstic tools and builds out the blocks of time for the day, using its judgement and also tunable parameters 
3. the visual layer: builds a dashboard and time history for the user. the dashboard allows manual _overlay_ edits to the raw AI estimate. so editing blocks of time, increasing block length, changing category, etc. 
	+ this also has many display options like how many hours went to which project for the day. seeing weekly hours to projects. viewing by project andhow much hours  (and which categories)
the daily block view of time you can hover each block and see where the data was sourced from (oh CAD for palisades project, it got its data from Chiefarchitect.exe and from chiefarchitect log time, etc.)

tunable parameters: 
AFK time, and such

### The AI layer

The AI layer is informed of rough categories in natural language, context stuffed:

```
projects im working on:
+ Palisades - owner name: Bob Smith, bsmith4@gmail.com, palisades address, ...
+ Hillside Dr - owner name: ...

categories of work:
+ CAD, uses chief architect or vector works
+ meetings, google meets and zoom and in person from google calandar and microsoft calandar
+ email writing
+ word doc writing
```

THEN the AI layer is the actually agent intelligent layer. It can ingest window titles, google calander events, sent emails. It might see a word doc title, maybe it can infer recipient/project from title, or maybe it actually goes and greps the document to see which project/folder it belongs in (using intelligence!) and correctly adds the block of time

Theres no hardcoding at all. Maybe put the keywords for program names in the context document fed into AI. But theres no "determinstically choose these programs only" type of thing. Got it?




