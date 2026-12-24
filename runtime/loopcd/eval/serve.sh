#!/bin/zsh
# Swap your normal Ollama for the patched build (localhost only), or back.
#   serve.sh patched off|fixed|adaptive [OMEGA]
#   serve.sh restore
# Env: OLLAMA_LOOPCD_BIN (default ../ollama-loopcd/ollama); OLLAMA_LAUNCHD_LABEL if your normal Ollama is your own
# LaunchAgent (e.g. local.ollama); otherwise the Homebrew service is stopped/started if it is running.
set -euo pipefail
HERE=${0:A:h}
BIN=${OLLAMA_LOOPCD_BIN:-$HERE/../ollama-loopcd/ollama}
STATE=$HERE/.normal-service
stop_patched() { pkill -f "$BIN serve" 2>/dev/null || true; sleep 2; }
stop_normal() {
  if [[ -n ${OLLAMA_LAUNCHD_LABEL:-} ]]; then
    launchctl bootout gui/$(id -u)/$OLLAMA_LAUNCHD_LABEL 2>/dev/null || true; echo launchd > $STATE
  elif brew services list 2>/dev/null | grep -qE "^ollama +started"; then
    brew services stop ollama >/dev/null; echo brew > $STATE
  else
    pkill -f "Ollama.app" 2>/dev/null && echo app > $STATE || echo none > $STATE
  fi
  sleep 2
}
start_normal() {
  case $(cat $STATE 2>/dev/null || echo none) in
    launchd) launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/$OLLAMA_LAUNCHD_LABEL.plist ;;
    brew) brew services start ollama >/dev/null ;;
    app) open -a Ollama ;;
  esac
  rm -f $STATE
}
wait_up() { for i in {1..30}; do curl -sf http://127.0.0.1:11434/api/version >/dev/null && return; sleep 1; done; }
case ${1:?usage} in
  patched)
    mode=${2:?mode}; omega=${3:-0.5}
    [[ -f $STATE ]] || stop_normal
    stop_patched
    [[ $mode == off ]] && mode=""
    # One request at a time: concurrent requests on this build triggered a macOS GPU kernel panic once.
    OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NUM_PARALLEL=1 INKLING_LOOPCD=$mode INKLING_LOOPCD_OMEGA=$omega \
      nohup $BIN serve > $HERE/serve-${2}-${omega}.log 2>&1 &
    wait_up; curl -s http://127.0.0.1:11434/api/version; echo " patched build up (LoopCD=${2}, omega=$omega)" ;;
  restore)
    stop_patched; start_normal; wait_up; echo "normal Ollama restored" ;;
esac
