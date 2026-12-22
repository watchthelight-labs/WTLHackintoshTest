#!/bin/bash
# <wtl> project: hackintosh-feature-test | file: tests/run.sh | author: watchthelight </wtl>
# Runs every tests/test_*.py. They need python3, bash, find and pgrep; no Mac, no zsh, no probe binary.
cd "$(dirname "$0")/.." || exit 2
fail=0
for t in tests/test_*.py; do
  echo "== $t"
  python3 "$t" || fail=1
done
exit $fail
