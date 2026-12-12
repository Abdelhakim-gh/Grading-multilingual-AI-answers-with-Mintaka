| Test | Estimate (95% interval) | Calls saved | Rule | Supported |
|:---|:---:|:---:|:---:|:---:|
| H1, Part A, Gemma | −0.68 (−2.13 to 0.00) | 21.5 | upper ≤ 1.0 | yes |
| H1, Part A, Qwen | −0.68 (−2.13 to 0.00) | 21.5 | upper ≤ 1.0 | yes |
| H1, Part A, Aya | −2.04 (−4.72 to 0.00) | 21.7 | upper ≤ 1.0 | yes |
| H1, Part B, Gemma | −0.89 (−2.71 to 0.00) | 19.0 | upper ≤ 1.0 | yes |
| H1, Part B, Qwen | −0.89 (−2.71 to 0.00) | 19.0 | upper ≤ 1.0 | yes |
| H1, Part B, Aya | −1.77 (−4.45 to 0.00) | 19.2 | upper ≤ 1.0 | yes |
| H1, main run, all 234 acceptances (exact) | 0 for every model |  | upper ≤ 1.0 | yes |
| H1, held-out, Gemma | −0.50 (−1.00 to −0.08) | 22.1 | upper ≤ 1.0 | yes |
| H1, held-out, Qwen | −0.33 (−0.67 to −0.08) | 22.1 | upper ≤ 1.0 | yes |
| H1, held-out, Aya | −1.50 (−2.66 to −0.58) | 22.2 | upper ≤ 1.0 | yes |
| H4, wrong share of 317 name-check acceptances (%) | 0.32; bound 1.49 |  | bound ≤ 1.00 | no |
| H3, M3 Gemma follows swapped key (%) | 52 (42 to 62) |  | no numeric rule | no |
| H3, M3 Qwen follows swapped key (%) | 62 (53 to 73) |  | no numeric rule | no |
| H3, M3 Aya follows swapped key (%) | 63 (54 to 73) |  | no numeric rule | no |
| H5, look-alike share of errors (%) | 6.3 (1.3 to 12.7) |  | upper < 25 | yes |
| H6, ambiguous minus clear, pooled (per 100) | −1.94 (−3.65 to −0.28) |  | upper < +2.0 | yes |
| H6, Gemma (per 100) | 0.28 (−2.06 to 2.66) |  | reported, no rule |  |
| H6, Qwen (per 100) | −1.44 (−3.25 to 0.37) |  | reported, no rule |  |
| H6, Aya (per 100) | −4.66 (−7.41 to −2.05) |  | reported, no rule |  |

*Note.* Extra wrong approvals are M4 minus M3 with the same model, per 100 answers, with 95% intervals. Calls saved are exact counts over all answers. H1 to H3 were set before the main run; H4 to H6 and the held-out H1 test were set before any answer to the held-out questions existed. H2 and H3 had no numeric rule; H2 is assessed in the text.
