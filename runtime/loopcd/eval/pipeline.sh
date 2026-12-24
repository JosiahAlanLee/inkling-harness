#!/bin/zsh
# Full LoopCD comparison, resumable. Takes ~10 hours on an M4 Max; run it with caffeinate:
#   nohup caffeinate -dimsu eval/pipeline.sh > eval/pipeline.log 2>&1 &
# 1. closed-book SimpleQA (300) + HumanEval (164) per config; eval.py resumes a partial results file
# 2. re-ask that config's empty QA answers with an always-answer system prompt (rerun.py)
# 3. search-enabled SimpleQA (100, the cli's real tools) for LoopCD off and the better LoopCD config
HERE=${0:A:h}
PY=${PYTHON:-python3}
cd $HERE
[[ -f data/simple_qa_test_set.csv ]] || ./get_data.sh
trap '$HERE/serve.sh restore' EXIT
for cfg in "off 0" "fixed 0.5" "adaptive 1.0"; do
  set -- ${=cfg}
  echo "$(date) === closed-book $1 $2"
  ./serve.sh patched $1 $2
  $PY -u eval.py "$1-$2" --qa 300 --he 164
  $PY -u rerun.py "$1-$2"
done
best=$($PY - <<'PYEOF'
import json
rows = {r["config"]: r for r in map(json.loads, open("results/summary.jsonl")) if r["config"].endswith("+rerun")}
cand = [c for c in ("fixed-0.5+rerun", "adaptive-1.0+rerun") if c in rows]
best = max(cand, key=lambda c: (rows[c]["qa_non_hallucination"], rows[c]["qa_index"])) if cand else "adaptive-1.0+rerun"
print(best.removesuffix("+rerun").replace("-", " "))
PYEOF
)
for cfg in "off 0" "$best"; do
  set -- ${=cfg}
  echo "$(date) === search $1 $2"
  ./serve.sh patched $1 $2
  ./search_eval.py "$1-$2" --n 100
done
echo "$(date) pipeline done"
