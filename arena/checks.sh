#!/usr/bin/env bash
# Everything about the arena that can be tested without a cloud. CI runs this on every pull request.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [ -n "${CI:-}" ]; then
  shellcheck checks.sh
fi

python3 -m unittest discover --start-directory parts
python3 parts/wrong.py
