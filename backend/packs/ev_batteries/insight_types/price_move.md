---
id: price_move
version: 1
reader: page_reader
default_tier: 3
audiences:
- investment
schema:
  type: object
  required:
  - commodity
  properties:
    commodity:
      type: string
    change_pct:
      type: number
    period:
      type: string
---
Reported change in lithium, nickel or cell prices.
