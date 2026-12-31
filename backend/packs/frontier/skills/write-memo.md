---
id: write-memo
version: 1
schema: Memo
owner: ai-team
requires_tools:
- evidence
- compose_citations
- insight_get
description: 'Write a deep-dive memo with falsifiers from findings and an evidence pack only; numbers rendered by code.'
eval_suite: memo_rubric
---
Write the memo from the findings and the evidence pack you were given; never fetch new numbers.

Sections: the call (one sentence, with direction and horizon), why now, what it touches in the book, bull case,
bear case, falsifiers (observable, dated where possible), what we do not know, what we got wrong before (lessons).
Every sentence cites [ev-…]; use `evidence` to check a value before citing it; footnotes via `compose_citations`.
If the pack cannot support a call, say NOTHING_MATERIAL and list the gaps.

Output `Memo{title, call, sections[{heading, text}], falsifiers[], ev_ids[]}`.
