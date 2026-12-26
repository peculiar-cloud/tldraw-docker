#!/usr/bin/env bash
# CI runs on Linux x64. Never put the caller's checkout on Python's import path.
set -euo pipefail
dest=$1
action_dir=$(cd "$(dirname "$0")" && pwd)
cd "$dest"
fetch() {
  local path=$1 digest=$2 output=$3
  curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 --max-time 90 \
    "https://github.com/$path" -o "$output"
  printf '%s  %s\n' "$digest" "$output" | sha256sum --check -
}
fetch github/gh-actions-lock/releases/download/v0.5.1/linux-amd64 \
  94009f287cfcc046ff371824824c203a8a44c981ca2dac344052744897c29c3a gh-actions-lock
fetch rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz \
  8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 actionlint.tar.gz
fetch gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz \
  551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb gitleaks.tar.gz
tar -xzf actionlint.tar.gz actionlint
tar -xzf gitleaks.tar.gz gitleaks
chmod 755 gh-actions-lock actionlint gitleaks
python3 -I -m venv venv
venv/bin/python -I -m pip --isolated install --disable-pip-version-check --only-binary=:all: \
  --require-hashes --no-deps --no-cache-dir -r "$action_dir/requirements.txt"
