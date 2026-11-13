---
name: vendor-gincommon
description: Re-vendor platform-gincommon's Platform Observability Registry and reference Prometheus rules at a released tag, then update the inventory, CI pin, pinned-vocabulary test, docs and CHANGELOG. Use when gincommon releases registry changes (a new domain, metric or rule) that fastapicommon must pick up.
argument-hint: <gincommon tag, e.g. v2.4.0>
disable-model-invocation: true
---

# Re-vendor platform-gincommon at `$ARGUMENTS`

The registry (`src/fastapicommon/metrics/registry.json`) and the reference rules
(`docker/prometheus/rules/*`) are owned by platform-gincommon and vendored **byte for byte**.
Never hand-edit them (a PreToolUse hook blocks Edit/Write on them); this skill copies them with
`cp`. Precedent: PR #50 (`b0fcdfd`, gincommon v2.3.0: `bff` + `portal`).

`GINCOMMON_DIR` defaults to `../../platform-gincommon` in the Makefile, but in this workspace the
checkout is at `../../go/platform-gincommon` from the repo root. Set
`G=$(cd ../../go/platform-gincommon && pwd)` and confirm `ls "$G/internal/obsregistry/registry.json"`
before anything else; pass `GINCOMMON_DIR="$G"` to every make target that takes it.

## 1. Preflight (stop and report if any fails)

- A tag argument was given and matches `^v[0-9]+\.[0-9]+\.[0-9]+$`.
- Working tree is clean; create a branch from `main`: `feat/vendor-gincommon-<tag>`.
- `git -C "$G" fetch --tags` then `git -C "$G" rev-parse "<tag>^{commit}"` succeeds. If the tag
  does not exist, stop: the change must be **released** in gincommon first (CI's parity job
  checks out `GINCOMMON_REF`, so an unreleased commit cannot pass).
- Note the current pin: `grep GINCOMMON_REF .github/workflows/validate-quality.yml`.

## 2. Understand the delta

Read gincommon's CHANGELOG for every version between the current pin and the tag, and diff the
vendored files at the tag:

```bash
git -C "$G" show "<tag>:internal/obsregistry/registry.json" > "<scratchpad>/registry-<tag>.json"
diff src/fastapicommon/metrics/registry.json "<scratchpad>/registry-<tag>.json"
git -C "$G" diff "<current pin>" "<tag>" -- docker/prometheus/rules internal/obsregistry/registry.json
```

Classify the change: new `domain` value(s), new / changed / removed metrics, label or bucket
changes, rule changes. A **removed or renamed** domain, metric or label is breaking for consumers —
stop and ask before continuing.

## 3. Copy the files at the tag (not gincommon's working tree)

```bash
git -C "$G" show "<tag>:internal/obsregistry/registry.json" > src/fastapicommon/metrics/registry.json
```

For each file in `git -C "$G" ls-tree --name-only "<tag>" docker/prometheus/rules/`, write it the
same way; remove local rule files gincommon no longer has.

## 4. Regenerate and pin

- `make metrics-inventory` (regenerates `docs/observability/metric-registry.md`).
- `.github/workflows/validate-quality.yml`: `GINCOMMON_REF: <tag>`.
- `make gincommon-parity GINCOMMON_DIR="$G"` after `git -C "$G" checkout <tag>` in a way that
  doesn't disturb its working tree (prefer `git -C "$G" worktree add <scratchpad>/gincommon-<tag> <tag>`
  and point `GINCOMMON_DIR` at that; remove the worktree afterwards).

## 5. Follow-on edits (only those the delta needs)

**New domain value(s):**
- `tests/unit/metrics/test_metrics_registry.py::test_domain_vocabulary_is_pinned`: add the value
  in registry order to the tuple, and point the `check_identity(...)` line at the newest value.
- `.env-example`: the `Registry domain (...)` comment.
- `docs/lld/platform-fastapicommon-lld.md`: the `Key vocabularies` line (`domain` ∈ …).

**New shared metric:** follow CLAUDE.md § Extending the Library → New metric (build it in
`PlatformMetrics.__init__`, add a `record_*` method, test it).

**Rule changes:** nothing beyond the copy unless a rule references a metric we don't emit —
`make metrics-lint` will say.

## 6. CHANGELOG

Under `## [Unreleased]`, in the right Keep-a-Changelog category (`### Changed` for an additive
vocabulary change, as in #50), one entry: what changed, why (gincommon's rationale, with its PR
number), and "re-vendored from platform-gincommon `<tag>`; `GINCOMMON_REF` bumped;
`metric-registry.md` regenerated". Release mechanics belong to a separate release PR.

## 7. Verify

```bash
env -u VIRTUAL_ENV make metrics-lint docs-check
env -u VIRTUAL_ENV uv run pytest tests/unit/metrics --no-cov
env -u VIRTUAL_ENV make test-ci
```

All must pass. Report the diff summary (`git diff --stat`) and the test results faithfully.

## 8. Commit and PR — only if the user asks

Commit message in the style of #50: `feat(metrics): vendor <what> from platform-gincommon <tag>`,
body listing each touched file and why. Do not merge: the user merges (code-owner rule).
