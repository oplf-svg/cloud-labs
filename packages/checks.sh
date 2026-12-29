#!/usr/bin/env bash
# Whether the site comes out the same, byte for byte, when it is built twice. If it did not, a package update could not be judged by
# what it changes (.github/scripts/packages_try.py). Needs Docker, so it runs in CI.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [ -n "${CI:-}" ]; then
  shellcheck packages/checks.sh
fi

# The tests of the finder and the fixed rules have to notice each planted mistake. Needs no Docker, so it comes first.
python3 .github/scripts/packages_wrong.py
python3 .github/scripts/packages_try.py --twice
