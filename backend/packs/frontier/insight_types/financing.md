---
id: financing
version: 1
schema:
  type: object
  properties:
    amount_usd:
      type:
      - number
      - 'null'
    valuation_usd:
      type:
      - number
      - 'null'
    metric:
      type: string
    value:
      type: string
  additionalProperties: true
reader: news_reader
audiences:
- investment
---
Funding rounds, valuations, filings, revenue and growth disclosures.
