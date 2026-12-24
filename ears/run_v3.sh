#!/bin/zsh
# Ears v3: from v2's adapter, captions + MTT Q&A + engineer Q&A (mix variants x3, raw takes when present), 1-hour GPU turns.
cd ~/clip-diffusion
F=$HOME/agent-jobs/inkling-ears-20261202/features; O=ears/adapter_v3
PY=/opt/homebrew/Cellar/omlx/0.8.4/libexec/bin/python3.11
until [[ -f $O/TRAINED ]]; do
  W=$HOME/agent-jobs/inkling-ears-20261202/mix-wild
  if [[ -f $W/WILD-FEATURES-DONE && ! -e $F/X_wild.npy ]]; then
    ln -sf ../mix-wild/X_wild.npy $F/X_wild.npy
    $PY ears/v3_data.py mix $F/../mix $F/qa_mix.jsonl $W | tail -2
  fi
  ./gpu_turn.sh $PY -u ears/adapter.py train $F $O --init ears/adapter_run --batch 2 --max-steps 3000 --lr 1e-4 --warmup 100 \
     --qa $F/qa_mtt.jsonl --qa $F/qa_mix.jsonl --qa $F/qa_mix.jsonl --qa $F/qa_mix.jsonl --qa-frac 0.6 --hours 1 2>&1 \
     | grep --line-buffered "\[adapter\]\|Error\|Trace"
  rc=${pipestatus[1]}
  if [[ $rc == 3 || $rc == 5 ]]; then sleep 60; continue; fi
  [[ $rc == 0 ]] || { echo "[v3] train turn failed (exit $rc)"; exit 1; }
  sleep 30
done
echo "V3 TRAINED"
