#!/bin/zsh
B=~/inkling-search/bench; PY=~/inkling-search/jobs/.venv/bin/python
while pgrep -f "bench.py v[23] " >/dev/null; do sleep 60; done
for r in v3 baseline v2; do $PY -u $B/bench.py $r --runner $B/runners/$r.py --jobs leviathan-rust-fm --minutes 75; done
