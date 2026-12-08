#!/bin/sh
set -eu
mkdir -p /logs/verifier
if [ -f /app/output.txt ] && [ "$(cat /app/output.txt)" = "43" ]; then
  printf '1\n' > /logs/verifier/reward.txt
else
  printf '0\n' > /logs/verifier/reward.txt
fi
