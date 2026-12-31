---
id: supply_deal
version: 1
reader: page_reader
default_tier: 3
audiences:
- investment
schema:
  type: object
  required:
  - counterparty
  properties:
    counterparty:
      type: string
    volume_gwh:
      type: number
    term_years:
      type: number
---
Multi-year offtake or supply agreement between a cell maker and an OEM or miner.
