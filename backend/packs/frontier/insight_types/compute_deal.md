---
id: compute_deal
version: 1
schema:
  type: object
  properties:
    counterparty:
      type: string
    capacity_mw:
      type:
      - number
      - 'null'
    value_usd:
      type:
      - number
      - 'null'
    term_years:
      type:
      - number
      - 'null'
    prepaid_share:
      type:
      - number
      - 'null'
    status:
      enum:
      - new
      - changed
      - delayed
      - cancelled
      - completed
      - unknown
  additionalProperties: true
reader: news_reader
audiences:
- investment
---
A compute, data-centre or chip supply agreement; capacity, price and term.
