---
id: safety_event
version: 1
schema:
  type: object
  properties:
    severity:
      enum:
      - low
      - medium
      - high
      - unknown
  additionalProperties: true
reader: news_reader
audiences:
- investment
---
A safety incident, evaluator access change, training pause or pace commitment.
