---
id: pricing
version: 1
schema:
  type: object
  properties:
    product:
      type: string
    old:
      type: string
    new:
      type: string
    change_pct:
      type:
      - number
      - 'null'
  additionalProperties: true
reader: news_reader
audiences:
- investment
- ai_team
---
An API or product price change, rate limit or cache-pricing change.
