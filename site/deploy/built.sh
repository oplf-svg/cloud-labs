#!/usr/bin/env bash
# The tests of a build that is about to be deployed, after build.sh: on the pages it has built, the ones that go out.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

npm test
python3 -m unittest discover --start-directory deploy
npm run e2e
node scripts/ran.mjs test-results/ran.json
