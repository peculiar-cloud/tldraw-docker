#!/usr/bin/env bash
# Both Linux x64 jobs scan the image they just built. The publishing job
# uses the immutable registry digest after pushing all architectures.
set -euo pipefail
version=v0.77.0
sha256=c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6
image=${1:?expected the image tag or digest}
dest=$(mktemp -d "${RUNNER_TEMP:?}/trivy.XXXXXXXX")
cd "$dest"
curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 --max-time 120 \
  "https://github.com/aquasecurity/trivy/releases/download/$version/trivy_${version#v}_Linux-64bit.tar.gz" -o trivy.tar.gz
printf '%s  trivy.tar.gz\n' "$sha256" | sha256sum --check -
tar -xzf trivy.tar.gz trivy
./trivy image --no-progress --format table --severity CRITICAL --ignore-unfixed --exit-code 1 "$image"
