#!/usr/bin/env bash
# Everything about the arena that can be tested without a cloud. CI runs this on every pull request.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [ -n "${CI:-}" ]; then
  tools=$(mktemp -d)
  ../bootstrap/scripts/install-terraform.sh "$tools"
  export PATH="$tools:$PATH"
  shellcheck checks.sh
fi

python3 -m unittest discover --start-directory parts
python3 parts/wrong.py
python3 -m unittest discover --start-directory deploy
python3 deploy/wrong.py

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
