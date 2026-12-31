---
id: talent_move
version: 1
schema:
  type: object
  properties:
    person:
      type: string
    from:
      type: string
    to:
      type: string
    role:
      type: string
  additionalProperties: true
reader: news_reader
audiences:
- investment
---
A key person joins, leaves or founds; stealth signals.
