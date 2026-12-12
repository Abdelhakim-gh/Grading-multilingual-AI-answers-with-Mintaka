# Hypotheses

These are the hypotheses of the first run, as written before any answer was generated. The
follow-up hypotheses H4 to H6 and the exploratory analyses are in `04-followup-plan.md`; the run
settings, samples and prompts are in `03-main-run-plan.md`.

- **H1 (main).** Checking names first, and asking a local model only when the name check cannot
  decide, uses fewer model calls than asking the model every time. It adds no more than the
  pre-set limit of wrong approvals (below).
- **H2.** Accepting other names and spelling variants recovers some correct answers. It also
  approves some wrong answers, when two different entries share a name or become the same after
  spelling changes.
- **H3 (key use).** Markers follow the answer key, not their memory. If the key is swapped to a
  different entry, their verdicts follow the swap. If verdicts do not follow the swap, model
  memory is affecting the grades, and the paper reports how often.

**Error limit for H1 (fixed before any run).** Marker 4 passes if it adds at most **1 wrong
approval per 100 answers** compared with the same model marking everything (Marker 3). The upper
end of the range has to stay below that limit. The limit does not change after results are seen.

**Uncertainty.** Every result is reported with a range computed by resampling whole questions, so
the five language versions of a question count as one question, not five.
