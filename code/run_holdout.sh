#!/usr/bin/env bash
# Hold-out run (plans/04-followup-plan.md). Same steps and settings as run_main.sh, natural answers only.
# Every step resumes from saved output. The Wikidata contact address is passed only through MGRADE_USER_AGENT.
set -euo pipefail
cd "$(dirname "$0")"
PY=./.venv/Scripts/python.exe
CFG=config/holdout.yaml
R=../results/holdout
ITEMS=../data/frozen/holdout_items.jsonl
ANSWERS=(--items $R/answers_gemma.jsonl --items $R/answers_qwen.jsonl --items $R/answers_aya.jsonl)

unload_all() {
  for tag in $($PY -c "from mgrade.config import load_config;print(' '.join(load_config('$CFG')['ollama']['models'].values()))"); do
    curl -s http://localhost:11434/api/generate -d "{\"model\":\"$tag\",\"keep_alive\":0}" > /dev/null || true
  done
  sleep 5
}

echo "== writers $(date +%H:%M)"
for m in gemma qwen aya; do unload_all; $PY -m mgrade.cli.generate --config $CFG --model $m --items $ITEMS; done

echo "== lookups in background $(date +%H:%M)"
$PY -m mgrade.cli.lookup_answers --config $CFG "${ANSWERS[@]}" > ../logs/holdout-lookups.out 2>&1 &
LOOKUP=$!

for m in gemma qwen aya; do
  unload_all
  echo "== markers $m $(date +%H:%M)"
  $PY -m mgrade.cli.mark --config $CFG --model $m "${ANSWERS[@]}"
done
unload_all

echo "== waiting for lookups $(date +%H:%M)"; wait $LOOKUP
echo "== name check and text rule $(date +%H:%M)"
$PY -m mgrade.cli.score_names --config $CFG "${ANSWERS[@]}"
echo "== done $(date +%H:%M)"
