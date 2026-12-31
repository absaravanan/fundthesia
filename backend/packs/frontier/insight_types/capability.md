---
id: capability
version: 1
schema:
  type: object
  properties:
    benchmark:
      type: string
    score:
      type: string
    model:
      type: string
  additionalProperties: true
reader: news_reader
audiences:
- investment
- ai_team
---
A frontier capability jump shown by a model card, eval or benchmark.
