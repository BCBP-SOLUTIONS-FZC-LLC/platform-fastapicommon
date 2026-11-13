---
name: security-bump
description: Fix pip-audit / Trivy findings: bump the flagged Python packages in uv.lock (and pyproject floors or build-constraints.txt when needed), re-pin the digest-pinned base images, add the CHANGELOG Security entry, and open the fix(security) PR. Use when CI's Quality (pip-audit) or Trivy job fails on an advisory.
disable-model-invocation: true
argument-hint: [CI run id with the findings] (optional)
---

# Security bump

Ported from platform-gincommon's `/security-bump`. Arguments: `$ARGUMENTS` (optional run id). Prefix `uv` / `make` with `env -u VIRTUAL_ENV` if another project's venv is active.

## 1. Collect the findings

- If you were given a run id: `gh run view <id> --log-failed | grep -E "GHSA-|PYSEC-|CVE-|Found [0-9]+ known|│ .* │ (CVE|GHSA)-"`. Otherwise run both scanners locally: `make vulncheck` (pip-audit over the locked environment) and `make scan` (needs Docker and a local `trivy`; it builds the example image and scans it with CI's severity settings: Debian packages in `python:*-slim` and the installed wheels).
- Sort each finding into one of four groups:
  - **runtime dependency** (in `[project].dependencies` or the `grpc` extra: fastapi, starlette, pydantic, structlog, prometheus-client, httpx, opentelemetry-*, grpcio, or one of their transitive deps): needs a lock bump; a fix above the declared floor may also need the floor raised.
  - **dev / tooling dependency** (the `dev` group: pytest, mypy, ruff, pre-commit, virtualenv, pip-audit, griffe, ...): lock bump only; consumers are unaffected.
  - **build dependency** (`build-constraints.txt`: hatchling and its deps): re-lock it.
  - **OS package** in the example image (openssl, zlib, libc, ...) or the `uv` / `python` base image: needs `make pin-base-images`, or a newer `python:3.X-slim`.
- Show the user the table (finding, severity, package, group, where it was found, fix version) before changing anything.

## 2. Branch

`git switch main && git pull --ff-only && git switch -c fix/security-<yyyy-mm-dd>`.

## 3. Apply the fixes

**Locked packages:** `uv lock --upgrade-package <pkg>==<fixed>` (or just `--upgrade-package <pkg>`), then `uv sync --extra grpc`. Never hand-edit `uv.lock`. If a runtime dependency's fix is above its floor in `pyproject.toml`, raise the floor only when consumers on the old version are actually exposed through this library's code paths, and say why in the CHANGELOG; otherwise leave the floor (CI's lowest-deps job tests the floors) and note that consumers should upgrade. Re-run `make vulncheck` and `make lock-check`.

**Build constraints:** `build-constraints.txt` is generated (exact versions + hashes); never hand-edit it. Raise the bound in `pyproject.toml` `[build-system].requires` if the fix needs it, run `make build-constraints` to re-lock, then `make build` (wheel + sdist + twine check + installed-wheel check).

**Base images:** `make pin-base-images` (Docker must be running; ask the user to start it if `docker info` fails). It re-resolves every `FROM` tag in the `Dockerfile` to its current digest. If `python:3.X-slim` has no fixed package, move to the next supported Python minor only after asking (it changes the example image's interpreter, and README/LLD describe it).

## 4. Verify

```bash
make vulncheck
make ci              # lock-check, format, lint, mypy, metrics-lint, docs-check, vulncheck, build, tests + coverage gate
make scan            # CI's image CVE gate (needs docker + trivy); the pre-push hook runs it too
make smoke-test      # example image /health, /metrics and tests/e2e; needs docker, else leave it to CI
```

Every finding from step 1 should be gone. Anything that remains needs a fix that doesn't exist yet: tell the user, and don't add an ignore (`--ignore-vuln`, a Trivy ignore file) without asking.

## 5. CHANGELOG, commit, PR (commit/push only when the user asks)

Under `## [Unreleased]`, add a `### Security` heading (the first category, before `### Changed (breaking)`), with one bullet per group: the advisory IDs, the impact on library code (does any `fastapicommon` code path reach the vulnerable function? say so plainly, or "dev tooling only, no runtime impact"), and the new version. A changed `uv.lock`, `pyproject.toml`, `build-constraints.txt` or `Dockerfile` needs this entry (`changelog-check.yml`).

Commit `fix(security): <packages>, re-pin base images`, ending with the session's attribution line. The PR body has the findings table, what changed, and the verification results. Tell the user that this PR unblocks every other open PR (their Quality/Trivy jobs fail on the same advisories), so merge it first and then re-run their CI (`gh run rerun <id> --failed`). The user merges it.

## 6. Follow-ups to tell the user

- Release: a PATCH, or MINOR if unreleased features are already waiting in `[Unreleased]` (use `/release`).
- For a runtime-dependency fix, consuming services must upgrade that package in their own lock, whether or not they take the new library release (the library's floor doesn't force it). platform-gincommon's image may need the same base-image re-pin if the finding is in a shared layer.
