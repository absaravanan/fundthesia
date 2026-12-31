# Offline AI-only prompt check

Ten fresh accepted findings, selected with seed 20261130 from 1,769 eligible original-cohort findings. Findings, sources and stories from the main pilot are excluded. This is a small offline comparison, not production replay or human validation.

- `frozen.json` and `selection.json`: exact inputs, full retained evidence, seeded population and non-overlap receipt.
- `protocol.md`: procedure declared before generation.
- `prompt-before.md` / `prompt-after.md`: version 2 and version 3 of claim repair.
- `output-before.json` / `output-after.json`: separate fresh-context Codex generations. Each used only `prompt_inputs`, not full source metadata. One generation per arm, no revision after review.
- `judge-packet.json`: candidate pairs shuffled with seed 20261201; prompt identities omitted.
- `judge-labels.json`: a third fresh-context Codex agent's judgments against full retained evidence. One judge; model biases may be shared.
- `pairing-private.json`: version mapping, disclosed after judgments are locked.
- `results.json`: reproducible counts and input hashes.

The fixed shuffle put the revised arm in position A for all ten pairs. This was discovered in the independent audit after the packet was issued; it was not altered or rerun. Position bias is therefore confounded with version. The exact Codex model snapshot is unavailable. Unlike production, every sampled accepted claim is sent for repair using the same generic review request; production repairs only claims flagged by its support judge, with that judge's structured feedback. Thus this checks the prompt in isolation, not the production routing or model. The local prompt change is not activated in the running demo database, and no historical outputs are overwritten.

Recompute the committed results with no database, network or model calls:

```bash
python3 scripts/verify-holdout.py
```

The verifier runs the frozen scorer in a temporary copy and compares the output byte for byte. Read the main evaluation report for interpretation and unresolved gaps.
