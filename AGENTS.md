# AGENTS.md

Guidance for AI coding agents working in Sanet.Forge.

## Overview

Sanet.Forge is the shared GitHub Actions automation repository for Sanet
projects. It contains `workflow_call` reusable workflows plus shared tooling
(jq filters and mise tasks) consumed by other repositories. It has no
application code and no .NET solution; `review-result.yml` is the only local
regression CI.

## Repository conventions

- Keep reusable workflows under `.github/workflows/` with the names documented
  in `README.md`; consumers pin them by path and immutable commit SHA.
- Callers own event triggers, concurrency groups, branch filters, permissions,
  and secrets. Reusable workflows receive context through `workflow_call`
  inputs/secrets and must not add top-level triggers.
- Shared tasks and pinned tool versions live in `mise.toml`; consuming
  repositories invoke them from the Sanet.Forge checkout at the workflow
  revision. Repository-local tasks such as `install-skills` stay here for
  Sanet.Forge's own self-triggers.
- Nested reusable workflow calls in this repository use
  `uses: $/.github/workflows/<file>` so they resolve to the same commit as the
  workflow that contains them.
- Keep the self-trigger wrappers thin: they own triggers, concurrency,
  permissions, secrets, and repository-specific inputs, while the reusable
  workflows own behavior.
- Never commit secrets. Keep comments focused on trust boundaries and
  non-obvious "why"; do not duplicate explanations.
- Workflow scripts run with `bash` and `set -euo pipefail`. Pin untrusted data
  by immutable SHA and treat PR head, issue, comment, and artifact content as
  untrusted data.

## Workflow trust model

- Workflows that perform automated review, validation, remediation, publishing,
  or other privileged work must not execute PR-controlled code while holding
  write credentials or PATs. Install trusted tooling from the default branch or
  the pinned workflow revision, then fetch PR content read-only as data.
- The owner-triggered `/oc` implementation agent is the intentional exception:
  it runs on same-repository issue/PR worktrees with a scoped `GITHUB_TOKEN`.
  Forks are refused before checkout, the run token cannot write
  `.github/workflows/**`, and PATs (`OPENCODE_BOT_TOKEN`, `RELEASE_TOKEN`) stay
  out of the agent worktree; publication runs in a separate fresh-runner job.
  Do not describe the agent's run token as read-only.
- Keep least-privilege `permissions:` on every job. The caller passes only the
  permissions and secrets the reusable workflow needs.
- Publishing runs in a separate fresh-runner job via a patch artifact; PATs
  (`OPENCODE_BOT_TOKEN`, then `RELEASE_TOKEN`) stay out of the agent worktree.
- Validate and clip agent output before publishing; fail closed on stale head or
  base, missing artifacts, or unverified inputs.
- Command workflows require the command to be the first word of the comment and
  re-check that the command is newer than the reviewed commit where applicable.

## Commands

- Validate workflow YAML: `mise run validate-workflows`
- Run shared review-result regression tests: `mise run test-review-result`
- Run OpenCode publish/report regression tests: `mise run test-opencode-publish`
- Install pinned shared tools: `mise install`
