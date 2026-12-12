# Can automatic grading catch hallucinated answers?

Code, data and saved outputs for a study of automatic grading of short answers in five languages
(Arabic, English, French, German and Spanish). The study compares a Wikidata name check with
model markers (local language models that judge an answer against a reference answer), and a
cascade that runs the name check first and calls a model marker only when the name check cannot
decide.

This repository accompanies a paper under review. Author details will be added after review.

## What is here

| Folder | Content |
|---|---|
| `plans/` | Hypotheses and decision rules written before each run: `00-hypotheses.md` (H1 to H3 and the error limit), `03-main-run-plan.md` (main run: prompts, samples, settings) and `04-followup-plan.md` (follow-up on held-out questions: H4 to H6 and two exploratory analyses) |
| `data/raw/mintaka/` | The Mintaka dev and test files, with their checksums |
| `data/frozen/` | Eligible questions, the drawn samples (main and held-out), the ambiguity flags and the difficult set |
| `data/wikidata*/` | Saved Wikidata entities, searches and answer lookups used by the name check |
| `results/` | Every model answer and marker verdict (`answers_*.jsonl`, `marks_*.jsonl`) and the computed metrics |
| `review/` | Reference grades: the main sheet (Grader A), the second-grader sheet `second_grader_main.csv` (Grader B), follow-up grades and the Grader C rechecks, the rule-check log, error types, and the difficult-set judgements (round two in `difficult_v2/round2/`) |
| `code/mgrade/` | The study package: eligibility, sampling, Wikidata fetch, name check, markers, cascade, scoring |
| `code/analysis/` | Scripts that produce every number, table and figure in the paper |
| `code/config/`, `code/prompts/` | Run settings and the marker prompts |
| `code/tests/` | Unit tests |
| `paper/` | Generated result tables and the LaTeX sources of the figures and tables |

In the paper, Grader A is the main reviewer, Grader B the second reviewer and Grader C the third
reviewer. Their grading rules are described in the paper's supplementary material.

## Set up

Python 3.11 or later.

```bash
cd code
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.lock.txt
pip install -e .
python -m pytest tests -q
```

## Reproduce the numbers

The model answers and marks are saved, so the analysis needs no GPU and no network. From `code/`:

```bash
python -m analysis.followup_confirm          # follow-up tests (H1 on held-out questions, H4 to H6)
python -m analysis.followup_exploratory main
python -m analysis.followup_exploratory holdout
python -m analysis.by_ambiguity
python -m analysis.followup_recheck score    # agreement between graders
python -m analysis.revision_numbers          # exact counts, per-language results, appendix tables
python analysis/make_tables.py               # paper/tables.md
python analysis/make_latex.py --compile      # figures and tables (needs a LaTeX installation)
```

## Run the models again

Regenerating answers and marks needs [Ollama](https://ollama.com) with `gemma4:12b`,
`qwen3.5:9b` and `aya-expanse:8b`, and a GPU with about 16 GB of memory. See `code/run_main.sh`
and `code/run_holdout.sh`. Wikidata requests need a User-Agent: set `MGRADE_USER_AGENT` to your
own contact string before fetching.

## Licences

- Code (`code/`): MIT licence, see `LICENSE`.
- Data, grades and saved outputs: CC BY 4.0, see `LICENSE-DATA.md`. The questions come from
  Mintaka (Amazon, CC BY 4.0). Wikidata content is CC0.
