#!/usr/bin/env bash
# The repair's check, rehearsed with fixes that a person wrote: the same containers, databases and filters, and no model. CI runs this on
# every pull request; the rehearsal itself only where what it rehearses has changed. It needs Docker and .NET.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [ -n "${CI:-}" ]; then
  shellcheck checks.sh
fi

python3 -m unittest discover --start-directory .
python3 rehearse.py
