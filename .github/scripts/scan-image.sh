#!/usr/bin/env bash
# Both Linux x64 jobs scan the image they just built. The publishing job
# uses the immutable registry digest after pushing all architectures.
set -euo pipefail
image=${1:?expected the image tag or digest}
dest=$(mktemp -d "${RUNNER_TEMP:?}/trivy.XXXXXXXX")
# Export just the CLI. BuildKit verifies the image digest without running it.
docker buildx build --output "type=local,dest=$dest" .github/scripts
cd "$dest"
./trivy image --no-progress --format table --severity CRITICAL --ignore-unfixed --exit-code 1 "$image"
