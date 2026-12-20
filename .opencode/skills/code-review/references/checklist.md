# GitHub Actions and Automation Code Review Checklist

Use this checklist to systematically evaluate workflow, shell, jq, and tooling
changes. Items are ordered by risk severity.

---

## 1. Security and Trust Boundaries

- [ ] **Untrusted input** - Are PR head, issue, comment, artifact, and file contents treated as untrusted data?
- [ ] **Expression injection** - Are `github.event.*`, inputs, and other untrusted values passed through `env:` instead of interpolated into `run:` scripts?
- [ ] **Checkout trust** - Does any privileged review/validation/publishing job check out or execute PR-head code? (The owner-triggered `/oc` implementation agent is the documented exception.)
- [ ] **Fork safety** - Are fork PRs refused or kept away from secrets and write tokens?
- [ ] **PAT isolation** - Do PATs stay out of agent-controlled worktrees and untrusted steps?
- [ ] **`pull_request_target`** - Does it avoid checking out repository content?
- [ ] **Pinning** - Are actions, reusable workflows, and fetched commits pinned to reviewed immutable refs/SHAs?
- [ ] **Secrets** - Are secrets forwarded only where needed and never logged or committed?

## 2. Correctness and Behavioral Regressions

- [ ] **Issue match** - Does the change implement the linked issue without unrelated scope?
- [ ] **Command gating** - Is the command first-word, non-bot, authorized, and checked against the reviewed commit where required?
- [ ] **Freshness** - Are head/base re-checked before publishing so stale results cannot overwrite newer ones?
- [ ] **Fail closed** - Do failed API calls, missing artifacts, malformed JSON, or empty results fail instead of silently passing?
- [ ] **Idempotency** - Are retries, re-runs, and sticky comments safe to execute multiple times?
- [ ] **Data integrity** - Does clipping/validation preserve the documented schema and avoid corrupting data?

## 3. Concurrency and State

- [ ] **Concurrency groups** - Do skipped events avoid cancelling valid in-progress runs?
- [ ] **Cancellation** - Do cancellation/cleanup paths avoid publishing superseded or partial results?
- [ ] **Races** - Can two runs race on branches, comments, labels, or artifacts?
- [ ] **Leases** - Are branch updates/deletes protected with force-with-lease or equivalent checks?

## 4. Permissions and Secrets

- [ ] **Least privilege** - Is top-level `permissions: {}` used with minimal job-level grants?
- [ ] **Caller grants** - Does the caller grant only what the reusable workflow needs?
- [ ] **Token scope** - Are GITHUB_TOKEN and PAT scopes appropriate for the operation (including workflow file writes)?
- [ ] **Secret contract** - Are required/optional secrets documented and guarded before privileged work?

## 5. Shell and Tooling

- [ ] **Error handling** - Do scripts use `set -euo pipefail` and propagate failures?
- [ ] **Quoting** - Are variables quoted and argument lists built with arrays?
- [ ] **Paths and files** - Are paths validated, temporary files cleaned up, and no traversal introduced?
- [ ] **jq correctness** - Do filters handle missing/wrong types and fail closed?
- [ ] **Tests** - Are shared filter/limit changes covered by `test-review-result` or other regression checks?

## 6. Reusable Workflow Contract

- [ ] **`workflow_call`** - Do reusable workflows avoid top-level triggers and document inputs/secrets/outputs?
- [ ] **Caller wrappers** - Do wrappers stay thin and own triggers, concurrency, permissions, and repo-specific inputs?
- [ ] **Nested calls** - Do nested calls use `uses: $/.github/workflows/<file>`?
- [ ] **README** - Are contract, input, secret, and tooling changes reflected in `README.md`?
- [ ] **mise** - Are shared tasks/tools updated in `mise.toml` when workflows depend on them?

## 7. Observability and Maintainability

- [ ] **Diagnostics** - Do failures produce actionable `::error::`/`::warning::` output without leaking secrets?
- [ ] **Comments** - Do comments explain trust boundaries and non-obvious "why" rather than restating code?
- [ ] **Naming** - Are workflow, job, and step names clear and consistent with existing patterns?
- [ ] **Duplication** - Is logic kept in the shared workflow instead of copied into callers?

---

## Quick Reference: Review Priority

| Priority | Category | Risk Level |
|----------|----------|------------|
| P0 | Secret exposure, privileged execution of untrusted code, destructive data loss | Critical |
| P1 | Broken workflow behavior, race conditions, regressions | High |
| P2 | Fail-open validation, missing error handling, maintainability risk | Medium |
| P3 | Contract/API design issue, maintainability concern | Medium |
| P4 | Style or documentation gap | Low |

Focus review effort on P0-P2 issues before addressing P3-P4 concerns.
