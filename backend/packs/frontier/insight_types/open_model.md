---
id: open_model
version: 2
schema:
  type: object
  properties:
    model:
      type: string
    licence:
      type: [string, "null"]
    params_b:
      type:
      - number
      - 'null'
    rank_note:
      type: string
  additionalProperties: true
reader: news_reader
audiences:
- investment
- ai_team
---
An open-weight model release; licence, size, rank and cost per task.
