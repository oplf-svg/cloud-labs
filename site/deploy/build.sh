#!/usr/bin/env bash
# Builds the site into site/out, which is what both clouds serve.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Whatever is known about a package by now is known before anything is built from it. Not for a look by the clock: it has to say
# whether somebody changed what is live, also on a day with a new warning about a package.
if [ "${GITHUB_EVENT_NAME:-}" != "schedule" ]; then
  node scripts/ask-osv.mjs package-lock.json scripts/looked-at.json
fi
npm ci --no-audit --no-fund
npm run build
rm -rf out
cp -R pages/dist out
node scripts/list-files.mjs out
