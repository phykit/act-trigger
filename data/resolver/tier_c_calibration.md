# Tier C calibration

Coders: A = claude-sonnet-5-5, B = claude-haiku-5-5 (blind to each other). Spend so far: $2.35 (cap $36).

| Measure | Value |
| --- | --- |
| Positives (known listed parent) | 250 |
| Accepted links on positives | 84 |
| Correct among accepted (precision) | 0.952 (gate >= 0.9) |
| Coverage (correct / positives) | 0.320 |
| Coder A alone correct | 0.584 |
| Coder B alone correct | 0.336 |
| Negatives (parent known, not US-listed) | 60 |
| False links on negatives | 0.050 (gate <= 0.1) |
| Call errors (A, B) | 103, 208: ['no json'] |

Gate: PASSED - full run proceeds.

Wrong accepted links (name, gold, accepted): Momenta Pharmaceuticals Inc. (JNJ vs MNTA); Momenta Pharmaceuticals, Inc. (JNJ vs MNTA); ChromaDex, Inc. (NAGE vs CDXC); Callidus Software, Inc. (SAP vs CALD)
