# Contributing

## Local Development

Use Node 26 from `.node-version` and the pnpm version in `package.json`.
Install Lefthook and Gitleaks on your PATH, then run `lefthook install`.
In an existing clone, check `git config --local --get core.hooksPath`. If it
points to `.husky/_`, run `git config --local --unset core.hooksPath` before
installing Lefthook. The hook checks staged files and scans them for secrets.
Use `pnpm fix` for Biome fixes. ESLint also checks React compiler constraints
and type-aware Fastify promises.

```sh
pnpm install --frozen-lockfile
pnpm dev
```

The Vite dev server runs on `http://localhost:5757` and proxies API calls to the Node server on `http://localhost:5858`.

## Checks

Run the same checks used by pull requests:

```sh
pnpm verify
docker build -t tldraw-docker:local .
```

## Dependency Updates

Renovate keeps pnpm dependencies, GitHub Actions, Docker base images, and Compose references up to date. The tldraw SDK packages are grouped so `tldraw`, `@tldraw/sync`, `@tldraw/sync-core`, and `@tldraw/assets` move together.

Stable tldraw SDK updates may be automerged after CI passes, including major releases, so matching container tags can be published without a manual release step.

Both container jobs use the same Trivy CLI. Review the version and image
digest in [the scanner Dockerfile](.github/scripts/Dockerfile) against the
official `aquasec/trivy` release. Buildx exports only the executable. The
jobs fail on a digest mismatch or a fixable critical vulnerability.
