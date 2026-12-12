# Prompt templates

- `writer_v0.txt` and `marker_v0.txt` are drafts. The worked examples (`examples_v0.json`) are filled after J03 picks the three prompt-example dev questions. For each language they hold one correct other name, one wrong look-alike and one unclear case, translated equivalently.
- The instructions are in English for every language; the question, key and answer stay in the item's language. This is a draft choice, to be confirmed in the trial.
- After the trial, the chosen version is copied to `*_v1.txt`, and its SHA-256 goes into `plans/03-main-run-plan.md`. Frozen files are never edited; a change means a new version number.
- The prompt-wording test (design 7b) uses `marker_v1b.txt`: the same meaning in different words, written before the trial results are seen.
