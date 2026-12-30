#!/usr/bin/env bash
# The look with a browser at the live copies, after the deploys. It needs no cloud.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

npm ci --no-audit --no-fund
# The same commit builds the same bytes, as the morning's look takes for granted: so this is the list each copy should serve.
npm run build
rm -rf out
cp -R pages/dist out
node scripts/list-files.mjs out
node scripts/look-live.mjs
