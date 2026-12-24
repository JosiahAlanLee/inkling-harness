#!/bin/zsh
# Ears v4: from v3, practice-room questions (four machines held out) mixed about half and half with a sample of v3's
# own questions; captions keep a quarter of each batch. One-hour GPU turns; then the v4 eval and v3's real-track eval.
cd ~/clip-diffusion
D=ears/v4/data; O=ears/adapter_v4; F=$HOME/agent-jobs/inkling-ears-20261202/features
PY=/opt/homebrew/Cellar/omlx/0.8.4/libexec/bin/python3.11
QA=(--qa $D/qa_v3keep.jsonl); for i in {1..7}; do QA+=(--qa $D/qa_practice.jsonl); done
until [[ -f $O/TRAINED ]]; do
  ./gpu_turn.sh $PY -u ears/adapter.py train $D $O --init ears/adapter_v3 --batch 2 --max-steps 3000 --lr 1e-4 --warmup 100 \
     $QA --qa-frac 0.75 --hours 1 2>&1 | grep --line-buffered "\[adapter\]\|Error\|Trace"
  rc=${pipestatus[1]}
  if [[ $rc == 3 || $rc == 5 ]]; then sleep 60; continue; fi
  [[ $rc == 0 ]] || { echo "[v4] train turn failed (exit $rc)"; exit 1; }
  sleep 30
done
echo "V4 TRAINED $(date +%H:%M)"
until ./gpu_turn.sh $PY -u ears/v4_eval.py $D ears/v4/eval ears/adapter_v3 ears/adapter_v4 --n 40 2>&1 | grep --line-buffered "v4-eval\|Error\|Trace"; [[ ${pipestatus[1]} != 3 && ${pipestatus[1]} != 5 ]]; do sleep 60; done
until ./gpu_turn.sh $PY -u ears/v3_eval.py $F ears/adapter_v4 ears/v4/eval-real --n 40 2>&1 | grep --line-buffered "v3-eval\|Error\|Trace"; [[ ${pipestatus[1]} != 3 && ${pipestatus[1]} != 5 ]]; do sleep 60; done
echo "V4 EVALUATED $(date +%H:%M)"
