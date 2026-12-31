#!/usr/bin/env bash
# Builds the site into site/out, which is what both clouds serve.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Whatever is known about a package by now is known before anything is built from it. Not for a look by the clock: it has to say
# whether somebody changed what is live, also on a day with a new warning about a package. And not where the packages that the
# owner last cleared are built beside this commit's, to compare (.github/scripts/packages_cleared.py): they are the ones with the notice.
if [ "${GITHUB_EVENT_NAME:-}" != "schedule" ] && [ "${CLEARED:-}" != "1" ]; then
  node scripts/ask-osv.mjs package-lock.json scripts/looked-at.json
fi
npm ci --no-audit --no-fund
# The made-up rounds of the arena are for tests only.
unset ARENA_TRIAL
npm run build
rm -rf out
cp -R pages/dist out
# A made-up round names an image of forty zeros.
if grep -rlE '"image": ?"0{40}"' out; then
  echo "A made-up round of the arena would be published." >&2
  exit 1
fi
node scripts/list-files.mjs out
