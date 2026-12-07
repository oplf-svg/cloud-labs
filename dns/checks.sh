#!/usr/bin/env bash
# Everything about the domain's stack and its looks that can be tested without Cloudflare. CI runs this on every pull request.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [ -n "${CI:-}" ]; then
  tools=$(mktemp -d)
  ../bootstrap/scripts/install-terraform.sh "$tools"
  export PATH="$tools:$PATH"
  shellcheck checks.sh
fi

python3 -m unittest discover --start-directory look
python3 -m unittest discover --start-directory deploy
# The front door's Worker, in the Node of .node-version, which CI sets up.
node --test infra/worker.test.mjs

(
  cd infra
  # -lockfile=readonly works only where the lock file has that platform's own checksums.
  if [ -n "${CI:-}" ]; then
    terraform providers lock -platform=linux_amd64 -platform=linux_arm64 -platform=darwin_arm64
    git diff --exit-code .terraform.lock.hcl
  fi
  terraform fmt -check -diff -recursive
  terraform init -backend=false -input=false -lockfile=readonly
  terraform validate
  terraform test
)
