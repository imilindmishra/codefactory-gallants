#!/bin/bash
# Records what the verifier sees, then rewards 1 only if the solution ran.
mkdir -p /logs/verifier
{
  echo "test_cwd=$(pwd)"
  echo "user=$(whoami)"
  echo "tests_dir=$(ls /tests | tr '\n' ' ' | sed 's/ $//')"
  echo "solution_dir=$([ -d /solution ] && ls /solution | tr '\n' ' ' | sed 's/ $//' || echo absent)"
  echo "solve_cwd=$(cat /app/solve_cwd.txt 2>/dev/null || echo none)"
  # A TCP connect is not proof: Harbor's egress sidecar redirects all TCP to a local proxy, so
  # the connect succeeds even under no-network. Only a real HTTP reply means the network is up.
  echo "net=$(timeout 8 bash -c 'exec 3<>/dev/tcp/1.1.1.1/80 && printf "HEAD / HTTP/1.0\r\nHost: 1.1.1.1\r\n\r\n" >&3 && head -c 5 <&3' 2>/dev/null | grep -q '^HTTP/' && echo up || echo down)"
} > /logs/verifier/mechanics.txt
if [ "$(cat /app/out.txt 2>/dev/null)" = "done" ]; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi
