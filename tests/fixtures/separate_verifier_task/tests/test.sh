#!/bin/bash
mkdir -p /logs/verifier
trap '[ -s /logs/verifier/reward.txt ] || echo 0 > /logs/verifier/reward.txt' EXIT
cd /app
{
  echo "pristine_before_apply=$(grep -q 'VALUE = 1' app.py && echo yes || echo no)"
  echo "agent_tmp_visible=$([ -e /tmp/agent_only ] && echo yes || echo no)"
  echo "patch_bytes=$(stat -c %s /logs/artifacts/agent.patch 2>/dev/null || echo absent)"
  echo "net=$(timeout 8 bash -c 'exec 3<>/dev/tcp/1.1.1.1/80 && printf "HEAD / HTTP/1.0\r\nHost: 1.1.1.1\r\n\r\n" >&3 && head -c 5 <&3' 2>/dev/null | grep -q '^HTTP/' && echo up || echo down)"
} > /logs/verifier/mechanics.txt
if [ -s /logs/artifacts/agent.patch ]; then
  git apply --binary /logs/artifacts/agent.patch
  echo "apply_exit=$?" >> /logs/verifier/mechanics.txt
fi
if python -c "import app; assert app.VALUE == 2" && [ -f newfile.txt ]; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi
