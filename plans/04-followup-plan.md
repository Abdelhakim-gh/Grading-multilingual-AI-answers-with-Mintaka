# Follow-up plan: new hypotheses and the held-out test

Written after the main-run results and before drawing the held-out sample, generating any held-out answer or grading any new answer.

**Author decision:** H1 to H3 stay exactly as set in `03-main-run-plan.md` and are reported with their outcomes. The hypotheses below are new. They came from reading the main-run results, and the paper says so. H4 to H6 and the repeat of H1 are tested on questions no model has seen. The two exploratory analyses partly reuse data already seen, so they have no pass rule.

The paper numbers the hypotheses H1 to H6. Earlier working notes used other labels: H1′ for H4, H4a for H5, H4b for H6, and H2′ and H3′ for the two exploratory analyses.

## 1. Why new hypotheses

- **H1 passed by construction.** Marker 4 can approve more wrong answers than Marker 3 only when the name check accepts a wrong answer. The name check never did in the review sample. The bootstrap upper end was 0.00 because no such case was seen, and a bootstrap cannot go above what it sees. Zero cases in 167 reviewed answers still allows a rate of about 1.8 per 100.
- **H2 was weak.** Spelling simplification changed few verdicts, and in Part A it left more answers undecided. A possible reason is that simplified names of different entries become identical.
- **H3 failed.** With a swapped key, the models followed the swap only 52 to 63 times per 100, and without a key they were right 68 to 73 times per 100.
- **The hard-name assumption failed.** Model wrong approvals were not higher for ambiguous names. In the 25 reviewed cases, no wrong approval was a look-alike name. They were related entities, other entities of the same kind, hedges, invented names and key errors.

## 2. Held-out data

- **Questions:** every question in the eligible test pool with complete names (`data/frozen/eligible_test.jsonl`, `complete_names` true) that is not in `data/frozen/test_sample.csv`: 741 − 500 = 241 questions (books 22, geography 129, films 90). None was used in the trial, the prompt examples or the difficult set, which all come from the dev split.
- **Writers:** one model per question, the same for all five languages. Drawn with seed 20261123 by shuffling questions within each topic and cycling gemma, qwen, aya, as in the main run (`code/analysis/holdout_items.py`). The draw gave writers gemma 81, qwen 80, aya 80, and 1,205 items, saved in `data/frozen/holdout_sample.csv` and `data/frozen/holdout_items.jsonl`.
- **Ambiguous-name flag:** already set for the whole eligible pool before any answer (`data/frozen/ambiguity_flags.csv`).
- **Everything else is the main-run setup without change:** prompts v0, models, temperature 0, think off, output caps, the M1 scorer, M2 `rules_v1` and `exact`, and the M4 rule. Config: `code/config/holdout.yaml`.
- **Wikidata:** answer lookups for the held-out answers go into a copy, `data/wikidata_holdout/`, so the main-run files and results do not change.

## 3. True grades

- **Grader:** the same grader, brief and rules as the main review. Grader A follows the main-review grading rules and is blind to marker verdicts.
- **What is graded.** No sampling and no weights. A wrong approval can only happen on an answer some marker accepted. Each of these sets is graded in full:
  - **G1 (for H4):** every natural answer, main run and held-out, that M2 `rules_v1` accepted and that has no true grade yet. The 42 main-run acceptances already in `review/sheet_main.csv` are left out of the main count, because they shaped H4. They are reported as a combined check.
  - **G2 (for H5, H6 and the H1 repeat):** every held-out answer accepted by at least one marker (M1, M2 either version, or M3 with any model).
- **Second grader:** Grader B grades a seeded random 50 of G1 ∪ G2, blind, with the same rules. Agreement is reported.
- **Error type:** a second Grader A pass types each answer graded wrong that at least one M3 model accepted. It sees the question, key and answer, but not the markers. Codebook, one type per answer:
  - `lookalike`: the name of a different entry whose name resembles the key's name in spelling or shares its main words (e.g. *Rocky II* for *Rocky*).
  - `related`: a different entry directly linked to the key, such as part and whole, place within place, person and role, creator and work, or work and award (e.g. the actor for the character).
  - `same_kind`: a different entry of the same kind, neither linked to the key nor similar in name.
  - `hedge`: two or more candidates given.
  - `invented`: names no real entry, or is garbled beyond identification.
  - `key_doubt`: the answer is defensible and the key is wrong, outdated or not the only answer.
  - When two types fit, the first in this order wins: `key_doubt`, `hedge`, `invented`, `lookalike`, `related`, `same_kind`.

## 4. Hypotheses and decision rules

Intervals are 95%. Bootstrap ranges resample whole questions, 10,000 draws, seed 20261123.

**H1 on held-out questions.** The H1 rule from `03-main-run-plan.md`, unchanged, on the 1,205 held-out answers. Wrong approvals are counted exactly, from G2, with no weights. Passes if, for each model, the upper end of the bootstrap range of (M4 − M3) wrong approvals per 100 answers is at most 1.0. Calls saved are reported.

**H4.** When the name check (M2 `rules_v1`) accepts an answer, the answer is wrong at most 1 time in 100.
- **Test set:** G1 without the 42 already-graded answers. Answers graded ambiguous are left out of the denominator.
- **Rule:** passes if the one-sided 95% Clopper–Pearson upper bound on the wrong share is at most 1.0%.
- **Power:** with about 300 graded acceptances, zero wrong answers gives a bound of about 1.0%, so a single wrong answer fails H4. This is strict, and we accept it.
- **Also reported:** the bootstrap range by question, main and held-out separately, and the combined count including the 42.
- **Why it matters:** Marker 4's extra wrong approvals per 100 answers can be no larger than (share of answers the name check accepts) × (wrong share among those acceptances). H4 therefore bounds H1 directly, without relying on a zero-event bootstrap.

Model markers' wrong approvals on natural answers come mainly from entities related to or of the same kind as the key, not from look-alike names (held-out data only):
- **H5.** Among held-out answers graded wrong and accepted by at least one M3 model, with `key_doubt` removed, `lookalike` is under a quarter. Passes if the upper end of the 95% bootstrap range of the `lookalike` share is below 25%.
- **H6.** Ambiguous names do not raise model wrong approvals. For M3 pooled over the three models, the wrong-approval rate per 100 answers is compared between ambiguous and clear answers (ambiguous minus clear). Passes if the upper end of the bootstrap range is below +2.0 per 100. The margin is twice the H1 limit. It is small next to the 9 to 21 per 100 look-alike approvals the models made on the difficult set.
- **Reported per model and per language**, with no extra rule.

**Exploratory analysis 1: name clashes (main and held-out data).** Spelling simplification makes names of different Wikidata entries identical, and this happens most in Arabic.
- **Measure 1:** per language, the share of answers whose M2 outcome is decided (one entry) under `exact` but undecided because several entries match under `rules_v1`.
- **Measure 2:** per language, the share of key names in the name index shared with another entry, `exact` against `rules_v1`.
- **Prediction:** Arabic has the highest share on both measures. No pass rule; the main-run aggregate was seen before this was written.

**Exploratory analysis 2: key following (saved key-test data).** A model marker resists a swapped key when it already knows the answer. On the 100 key-test answers, per model, the rate of following the swapped key is compared between answers it judged right with no key and the rest. Prediction: lower when it was right with no key. Bootstrap range of the difference, by pair. No pass rule, since the aggregates were seen.

## 5. What would change the paper

- **If H4 passes:** the paper can state a bound on the name check's errors that does not rest on a zero-event bootstrap.
- **If H4 fails:** we report the wrong acceptances and their types, and H1 is reported with that limit.
- **H5 and H6, pass or fail:** either way they decide whether the paper says the risk in natural answers is related entities rather than look-alike names.
