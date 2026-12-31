---
id: peer_move
version: 1
schema: {type: object, properties: {filer: {type: string}, ticker: {type: string}, kind: {enum: [new, exit, add, trim]}}}
audiences: [investment]
---
A peer fund opened, exited, added to or trimmed a position shared with or relevant to our book (13F, by filing date).
