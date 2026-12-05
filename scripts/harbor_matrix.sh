#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

harbor=.venv/bin/harbor
[ -x "$harbor" ] || harbor=harbor
python=.venv/bin/python
[ -x "$python" ] || python=python3
export harbor python

if [ $# -eq 0 ]; then
  for dir in output/tasks/*/; do set -- "$@" "$(basename "$dir")"; done
fi
for task in "$@"; do
  [ -f "output/tasks/$task/task.toml" ] || { echo "harbor_matrix: no package output/tasks/$task" >&2; exit 2; }
  for agent in nop oracle; do
    out=output/harbor_runs/$task/$agent
    [ ! -e "$out" ] || { echo "harbor_matrix: $out exists; move it away first" >&2; exit 2; }
  done
done

run() {
  local task=$1 agent out line status=0
  mkdir -p "output/harbor_runs/$task"
  for agent in nop oracle; do
    out=output/harbor_runs/$task/$agent
    "$harbor" run -p "output/tasks/$task" -a "$agent" -k 1 -o "$out" --no-delete -y >"$out.log" 2>&1 || true
    line=$("$python" - "$out" "$agent" <<'EOF'
import json
import sys
from pathlib import Path

out, agent = Path(sys.argv[1]), sys.argv[2]
found = list(out.glob("*/*/result.json"))
data = json.loads(found[0].read_text()) if len(found) == 1 else {}
reward = ((data.get("verifier_result") or {}).get("rewards") or {}).get("reward")
error = (data.get("exception_info") or {}).get("exception_type")
ok = len(found) == 1 and error is None and reward == {"nop": 0.0, "oracle": 1.0}[agent]
print(f"{'ok' if ok else 'unexpected'} reward={reward} exception={error} trials={len(found)}")
EOF
)
    echo "HARBOR_MATRIX: $task $agent $line"
    case $line in ok*) ;; *) status=1 ;; esac
    for trial in "$out"/*/*/; do
      [ -f "$trial/result.json" ] || continue
      name=$(basename "$trial" | tr '[:upper:]' '[:lower:]')
      docker image rm -f "${name}__env-main" "${name}__verifier__trial-main" >/dev/null 2>&1 || true
    done
  done
  return $status
}
export -f run

if printf '%s\n' "$@" | xargs -P 2 -I{} "$BASH" -c 'run "$1"' _ {}; then
  echo "HARBOR_MATRIX: PASS"
else
  echo "HARBOR_MATRIX: FAIL" >&2
  exit 1
fi
