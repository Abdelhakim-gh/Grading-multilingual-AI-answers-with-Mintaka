# Main-run plan

Written after the trial and before the main run. It fixes the design where the rules give a clear answer. Nothing here changes a hypothesis, a topic, a language or the error limit.

## 1. Trial gates (`results/trial/gates.json`)

| Gate | Threshold | Trial |
|---|---|---|
| Marker output readable at first try | ≥ 0.95 | 0.9971 |
| Readable after one retry | ≥ 0.99 | 1.0000 |
| Written answers that are a short name in the right language | ≥ 0.90 | 0.9530 |
| Wikidata coverage of answer entries | ≥ 0.95 | 1.0000 |
| Mean seconds per model call | ≤ 5.5 for the full design | 1.379 |
| Author time (gate 3) | ≤ 15 h | not applicable: the graders set the true grade |

Decision: **full design**, as the gate rule says. All three models write and mark every answer.

## 2. What is fixed

- **Prompts:** writer `v0`, marker `v0`, and the second marker wording `v0b` (wording test only). No prompt changed after the trial outputs were seen. The single change to `v0b` (its examples and key line use its own labels) was made before any `v0b` output existed.
- **Worked examples:** `code/prompts/examples_v0.json`.
- **Models:** gemma4:12b, qwen3.5:9b, aya-expanse:8b through Ollama, temperature 0, seed 20261119, thinking off, output caps 32 (writer) and 16 (marker) tokens.
- **Name rules:** `exact` and `rules_v1`; no cross-language labels.
- **Sample:** the 500 test questions in `data/frozen/test_sample.csv`, with the ambiguity flag set before any answer was generated.
- **Difficult set:** `data/frozen/difficult.jsonl`. It has 300 items: 30 correct other names and 30 wrong look-alikes per language. 100 of them are key-test items (10 pairs per language), and 30 other names are held out of the name index.
- **Error limit for H1:** Marker 4 may add at most 1 wrong approval per 100 answers compared with Marker 3, judged on the upper end of the bootstrap range. The limit was set before the trial.
- **True grade (author decision):**
  - Grader A sets the true grade of the 300 review answers. It is blind to all marker verdicts and follows the written grading rules used in the trial.
  - Grader B grades 50 of the same answers without seeing the first grades. Agreement is reported.
  - Hedge rule: an answer offering two different entries is wrong.
  - Gloss rule: a name with the same name in brackets in another language is graded on the entry a reader would take it to name. The trial case `فتاة مع المشاكسين (Mean Girls)` was graded correct under this rule.

## 3. Main-run order

1. Writers: `generate --config config/main.yaml --model <m>` for gemma, qwen and aya (2,500 answers).
2. Answer lookups: `lookup_answers` on the three answer files, with `MGRADE_USER_AGENT` set at runtime.
3. Markers on the natural answers: `mark --model <m>` for each model on all three answer files (7,500 calls).
4. Difficult set: `mark --model <m> --items data/frozen/difficult.jsonl` for the real key (900 calls). The key test runs with `--key-version none` and `swap` (600 calls). The wording test runs with `--prompt-version v0b --key-test-only` (300 calls).
5. `score_names` on all answer files and the difficult set.
6. `review_sheet`, then Grader A sets the true grades, then Grader B grades its 50, then `score`.
7. Tables and figures, from the saved files only.

Expected model calls: 11,800, at about 1.4 s each, which is about 4.5 h of GPU time.
