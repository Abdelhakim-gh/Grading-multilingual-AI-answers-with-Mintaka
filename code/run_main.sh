#!/usr/bin/env bash
# Main run, in the order of plans/03-main-run-plan.md section 3. Every step resumes from saved output.
# The Wikidata contact address is passed only through MGRADE_USER_AGENT and never saved.
set -euo pipefail
cd "$(dirname "$0")"
PY=./.venv/Scripts/python.exe
CFG=config/main.yaml
R=../results/main
ANSWERS=(--items $R/answers_gemma.jsonl --items $R/answers_qwen.jsonl --items $R/answers_aya.jsonl)
DIF=../data/frozen/difficult.jsonl

unload_all() {  # one model in memory at a time (a model switch with another loaded failed on 23 Nov)
  for tag in $($PY -c "from mgrade.config import load_config;print(' '.join(load_config('$CFG')['ollama']['models'].values()))"); do
    curl -s http://localhost:11434/api/generate -d "{\"model\":\"$tag\",\"keep_alive\":0}" > /dev/null || true
  done
  sleep 5
}

echo "== writers $(date +%H:%M)"
for m in gemma qwen aya; do unload_all; $PY -m mgrade.cli.generate --config $CFG --model $m; done

LOOKUP=""
if [ "${LOOKUPS:-1}" = 1 ]; then
  echo "== lookups start in background $(date +%H:%M)"
  $PY -m mgrade.cli.lookup_answers --config $CFG "${ANSWERS[@]}" > ../logs/main-lookups.out 2>&1 &
  LOOKUP=$!
fi

for m in gemma qwen aya; do
  unload_all
  echo "== markers $m $(date +%H:%M)"
  $PY -m mgrade.cli.mark --config $CFG --model $m "${ANSWERS[@]}"
  $PY -m mgrade.cli.mark --config $CFG --model $m --items $DIF
  $PY -m mgrade.cli.mark --config $CFG --model $m --items $DIF --key-version none
  $PY -m mgrade.cli.mark --config $CFG --model $m --items $DIF --key-version swap
  $PY -m mgrade.cli.mark --config $CFG --model $m --items $DIF --prompt-version v0b --key-test-only
done
unload_all

if [ -n "$LOOKUP" ]; then echo "== waiting for lookups $(date +%H:%M)"; wait $LOOKUP; fi
echo "== done $(date +%H:%M)"
