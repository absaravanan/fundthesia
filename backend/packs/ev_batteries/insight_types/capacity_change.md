---
id: capacity_change
version: 1
reader: page_reader
default_tier: 3
audiences:
- investment
schema:
  type: object
  required:
  - site
  properties:
    site:
      type: string
    capacity_gwh:
      type: number
    status:
      type: string
---
New, expanded, delayed or cancelled cell or refining capacity.
