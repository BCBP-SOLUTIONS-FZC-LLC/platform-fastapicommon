---
name: release
description: Cut a platform-fastapicommon release: pick the SemVer bump from [Unreleased], open the chore(release) PR (version, CHANGELOG, status lines), then tag the merged commit so release.yml publishes it to PyPI. Use when asked to release / tag vX.Y.Z.
disable-model-invocation: true
argument-hint: [vX.Y.Z | vX.Y.Z-rc.N] (optional; derived from the CHANGELOG if omitted)
---

# Release

Ported from platform-gincommon's `/release`. Requested version: `$ARGUMENTS` (if empty, work it out in step 1). The package is pre-1.0: `VERSIONING.md` allows a break as a MINOR, but only as a **recorded exception** (`VERSIONING.md` § Recorded exceptions). `1.0.0` is a decision for the user, not this skill: stop and discuss.

## 1. Pre-flight

```bash
git fetch origin --tags && git switch main && git pull --ff-only
git log --oneline "$(git describe --tags --abbrev=0)"..HEAD
sed -n '/## \[Unreleased\]/,/^## \[/p' CHANGELOG.md
gh run list --branch main --workflow CI --limit 1   # main must be green
gh pr list --state open                             # anything that should go in first?
```

- `[Unreleased]` must not be empty, and every merged change to `src/`, `pyproject.toml`, `uv.lock`, `build-constraints.txt` or the `Dockerfile` since the last tag should have a bullet. If one is missing, add it in this release PR.
- Version: **PATCH** = `### Security` / `### Fixed` only. **MINOR** = anything additive (`### Added` / `### Changed` that is backward compatible: a new registry domain, a new setting, a new metric), or a pre-1.0 break that is recorded in `VERSIONING.md` (`### Changed (breaking)` / `### Removed (breaking)`). If the user gave a version that disagrees, say so.
- `make api-compat` (griffe against the last tag) must agree with the classification: a reported break with no `(breaking)` entry is a stop.
- If `main`'s Quality (`pip-audit`) or Trivy job is red on advisories, do `/security-bump` first. The release workflow runs the same gates and will fail.

## 2. Release PR

Branch `chore/release-vX.Y.Z` from `main`. Precedent: `4f89f33` (v0.5.0, #60). Change, in one commit:

- **Version:** `pyproject.toml` `[project].version`, `src/fastapicommon/__init__.py` `__version__`, `tests/unit/test_package.py`'s assertion, then `uv lock` (the lock records the project version).
- **`CHANGELOG.md`:** rename `## [Unreleased]` to `## [X.Y.Z] - <today, YYYY-MM-DD>` and add a new empty `## [Unreleased]` above it. Under the new heading add a versioning note in the style of 0.5.0: `> **Versioning:** this release is **X.Y.Z**, a MINOR/PATCH: <summary>. <who must act and how>.` At the bottom, point `[Unreleased]` at `compare/vX.Y.Z...HEAD` and add `[X.Y.Z]: …/compare/v<previous>...vX.Y.Z` (this repo keeps its link references current).
- **Status lines** (only what the release changes; grep for the previous version): `README.md` version table (new row as *Current*, previous one superseded); `VERSIONING.md` support table (and § Recorded exceptions for a pre-1.0 break; § Python/gincommon table if either changed); `SECURITY.md` supported versions when the minor line changes; the LLD (`docs/lld/platform-fastapicommon-lld.md`) Status row, a new revision-history row and the release table; `ARCHITECTURE.md` where it names the release; `.claude/CLAUDE.md` **Status** line and `.claude/operations.md` status. Then run the `docs-consistency-reviewer` agent on the diff.

Check locally:

```bash
env -u VIRTUAL_ENV make release-guard TAG=vX.Y.Z   # version == tag, CHANGELOG section present
env -u VIRTUAL_ENV make ci                         # every gate, coverage ≥ 90% (currently 100%)
```

Commit `chore(release): vX.Y.Z` with a body like `Bump the version to X.Y.Z (pyproject.toml, __version__, the package test, uv.lock), date CHANGELOG [X.Y.Z] <date> with its compare link, and <status files>. <one-line summary of what the release contains with PR numbers>.` and the session's attribution line. Open the PR only when the user asks. **The user merges it** (code-owner rule); don't merge.

## 3. Tag (after the release PR is merged, only when the user asks)

```bash
git switch main && git pull --ff-only
git log --oneline -5        # find the merged chore(release) commit
git diff --stat <release-sha> HEAD -- src pyproject.toml uv.lock build-constraints.txt Dockerfile   # if main moved on: tooling only?
git tag -a vX.Y.Z -m "vX.Y.Z" <release-sha> && git push origin vX.Y.Z
```

Tag the merged `chore(release)` commit by its SHA, so the tag matches its CHANGELOG section even if tooling PRs merged after it. If library code changed after it, stop and ask the user: that code is not in the CHANGELOG section. The pre-push hook runs `make scan` (Trivy) before the tag push goes out; let it run, or skip it with `SKIP_TRIVY=1`.

`verify-release-tag.sh` refuses a tag that isn't on HEAD of the checkout or isn't reachable from `origin/main`. Never tag a branch. A manual `workflow_dispatch` of `release.yml` takes the tag as input and must run from `main` or the tag.

Watch it: `gh run list --workflow release.yml --limit 1`, then `gh run watch <id> --exit-status`. The workflow runs verify → validate-test / validate-quality / api-compat → build-image → trivy, smoke, interop → dist → push (example image) → pypi-publish → publish (GitHub release). Interop failures from the pg service or a Rekor 502 are usually transient: `gh run rerun <id> --failed`. If jobs fail within seconds, check `gh run view <id>` for a GitHub billing message before debugging.

## 4. Afterwards

- `gh release view vX.Y.Z`, and confirm PyPI has it: `curl -s https://pypi.org/pypi/platform-fastapicommon/X.Y.Z/json` returns the release with its wheel and sdist (`uv` has no `pip index` subcommand).
- `platform-interop-tests`' `python-probe` needs nothing: it takes this library as an editable path dependency on the sibling checkout, its `uv.lock` is gitignored, and interop CI checks out fastapicommon at the ref it is given (`release.yml` passes the tag). The release's *Cross-language compatibility* job already ran it against the tag.
- Tell the user which consumers need to act: the services that asked for the change (for example the LLM service for a new registry domain: upgrade, set `OBSERVABILITY_DOMAIN`, re-test); for a security release, every service on the line.
