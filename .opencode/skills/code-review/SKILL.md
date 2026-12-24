---
name: code-review
description: "Review GitHub Actions workflows, reusable workflows, shell scripts, jq filters, and mise tooling for correctness, security, trust-boundary violations, and behavioral regressions. USE FOR: reviewing a pull request or patch in Sanet.Forge or another CI/automation repository; checking workflow permissions, secret exposure, untrusted-input handling, shell/jq robustness, and workflow_call contracts. DO NOT USE FOR: application code in unrelated stacks; generic tasks that do not need this guidance."
compatibility: "Works for reusable workflows, caller wrappers, shared shell/jq tooling, and infrastructure documentation."
metadata:
  opencode/autoinvoke: false
---

# GitHub Actions and Automation Code Review

<!--
Committed here so the CI reviewer runs the exact checklist that was reviewed
with this repository. Update it deliberately, in its own change.
-->

## Trigger On

- reviewing a pull request or patch in a GitHub Actions/automation repository
- checking for behavioral regressions in reusable workflows or caller wrappers
- auditing permissions, secrets, trust boundaries, shell, jq, or mise tasks

## References

- [checklist.md](references/checklist.md) - comprehensive code review checklist organized by risk priority
- [patterns.md](references/patterns.md) - common patterns and anti-patterns for workflows, trust boundaries, shell, and jq
- [result-schema.md](references/result-schema.md) - canonical PR review result JSON schema and shape rules

## Workflow

1. Prioritize security, data loss, correctness, concurrency, and trust-boundary issues before style concerns. Use the [checklist](references/checklist.md) P0-P2 categories first.
2. Check whether untrusted PR, issue, comment, artifact, or file content can reach a privileged shell, credential, or write operation. Refer to [patterns.md](references/patterns.md) for common pitfalls.
3. Check `permissions:`, secret forwarding, fork handling, SHA pinning, freshness checks, and fail-closed behavior.
4. Inspect shell steps for error handling (`set -euo pipefail`), quoting, injection, partial failures, and race conditions; inspect jq filters for schema and fail-closed behavior.
5. Verify `workflow_call` inputs/outputs/secrets and README contracts stay compatible, and that callers own triggers/concurrency while reusable workflows own behavior.
6. Keep findings concrete, reproducible, and tied to specific files or behavior.

## Key Review Patterns

### Trust boundaries
- Review, validation, remediation, and publishing jobs must not check out or execute PR-head code; fetch PR content as read-only data pinned by immutable SHA. The owner-triggered `/oc` implementation agent is the documented exception: forks are refused, the run token cannot write workflows, and PATs stay isolated.
- Fork PRs must not reach secrets or write tokens; `pull_request_target` must not check out repository content.
- PATs and write tokens required for publication stay out of agent-controlled worktrees; publishing runs on a fresh runner from a patch artifact.
- Commands must be first-word, non-bot, authorized, and newer than the reviewed commit where applicable.

### Permissions and secrets
- Top-level `permissions: {}` with least-privilege job-level grants.
- Callers pass only the permissions and secrets the reusable workflow needs.
- Never interpolate untrusted `github.event.*` values directly into `run:` scripts; pass them through `env:`.

### Shell and jq
- Use `set -euo pipefail`, quote variables, use arrays for argument lists, and handle failed API calls as errors rather than empty success.
- Validate/clip agent output before publishing; fail closed on malformed, stale, or missing data.
- jq filters must handle missing/wrong-typed fields and be covered by regression tests when shared limits or filters change.

### Reusable workflow contract
- Reusable workflows use `workflow_call` and must not add top-level triggers.
- Caller wrappers own triggers, concurrency, branch filters, permissions, and repository-specific inputs.
- Nested calls in this repository use `uses: $/.github/workflows/<file>`.

## Deliver

- ranked review findings with file references
- clear residual risks
- brief summary of what changed only after findings

## Validate

- findings describe security, behavioral, or maintainability-impacting risk
- assumptions are stated when repo context is incomplete
- YAML parsing and jq regression tests are left to deterministic CI, not this review
- no trivial style nit hides a more serious issue
