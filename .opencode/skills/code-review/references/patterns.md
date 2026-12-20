# GitHub Actions and Automation Review Patterns

This reference covers common patterns and anti-patterns for GitHub Actions
trust boundaries, shell robustness, jq filters, and reusable workflow contracts.

---

## Trust Boundaries

### Pattern: Untrusted Input Through `env:`

Expressions interpolated directly into a `run:` script are evaluated as code.

```yaml
# GOOD: untrusted value passed as data
- name: Process comment
  env:
    COMMENT_BODY: ${{ github.event.comment.body }}
  run: |
    set -euo pipefail
    first_line="${COMMENT_BODY%%$'\n'*}"
    printf '%s\n' "${first_line}"

# BAD: expression interpolation can break out of quoting
- name: Process comment
  run: echo "${{ github.event.comment.body }}"
```

### Pattern: Pinned Read-Only PR Head

Review, validation, remediation, and publishing jobs should install trusted
tooling first, then fetch the PR head by immutable SHA as data. The
owner-triggered `/oc` implementation agent is the documented exception: it
runs on a same-repository worktree with a scoped run token while forks are
refused and PATs stay isolated.

```yaml
# GOOD: immutable SHA and no execution
- run: |
    set -euo pipefail
    git fetch --no-tags --depth=1 origin "${HEAD_SHA}"
    git worktree add --detach .review/head "${HEAD_SHA}"
    test "$(git -C .review/head rev-parse HEAD)" = "${HEAD_SHA}"

# BAD: mutable ref and executing PR code in a privileged job
- run: |
    git fetch origin main
    git checkout FETCH_HEAD
    ./scripts/build.sh
```

### Pattern: Patch Artifact Publication

Agent output crosses a trust boundary as a patch artifact and is applied as
data on a fresh runner.

```yaml
# GOOD: separate privileged publish job, hooks disabled
- run: |
    set -euo pipefail
    git -c core.hooksPath=/nonexistent apply --index changes.patch
    git -c core.hooksPath=/nonexistent commit --no-verify -m "${subject}"

# BAD: publishing from the agent worktree with a PAT available
```

### Pattern: `pull_request_target` Without Checkout

```yaml
# GOOD: only posts a comment, never checks out PR content
on:
  pull_request_target:
    types: [opened, reopened, ready_for_review, edited]
jobs:
  notice:
    permissions:
      pull-requests: write
    steps:
      - uses: marocchino/sticky-pull-request-comment@v4
```

---

## Permissions and Secrets

### Pattern: Top-Level Deny, Job-Level Grant

```yaml
# GOOD
permissions: {}
jobs:
  review:
    permissions:
      contents: read
      pull-requests: write
```

### Anti-Pattern: Overbroad Write Tokens

```yaml
# BAD: every job gets write access even when only one publishes
permissions: write-all
```

### Pattern: Guard Required Secrets Before Work

```yaml
# GOOD
- name: Guard secrets
  env:
    OPENCODE_API_KEY: ${{ secrets.OPENCODE_API_KEY }}
  run: |
    set -euo pipefail
    if [ -z "${OPENCODE_API_KEY}" ]; then
      echo "::error::Missing required secret: OPENCODE_API_KEY"
      exit 1
    fi
```

---

## Shell Robustness

### Pattern: Strict Mode, Quoting, and Arrays

```bash
# GOOD
set -euo pipefail
args=(-c "$coverage_file")
for file in "${files[@]}"; do
  args+=(--include "$file")
done
command "${args[@]}"

# BAD: word splitting, globbing, and no strict mode
command -c $coverage_file --include $file
```

### Pattern: Fail on Failed API Calls

```bash
# GOOD: an API failure fails the step
if ! result="$(gh api "repos/${REPO}/pulls/${PR}")"; then
  echo "::error::Could not resolve pull request #${PR}"
  exit 1
fi
state="$(jq -r '.state // empty' <<<"${result}")"

# BAD: an error body is treated as a valid response
result="$(gh api "repos/${REPO}/pulls/${PR}" 2>/dev/null || true)"
```

### Pattern: Race-Safe Ref Updates

```bash
# GOOD: lease prevents deleting a ref that moved
git push origin --delete "${HEAD_REF}" \
  --force-with-lease="refs/heads/${HEAD_REF}:${EXPECTED_SHA}"
```

---

## jq and Result Validation

### Pattern: Validate Types and Fail Closed

```bash
# GOOD: reject wrong shape instead of defaulting to success
if ! jq -e 'type == "object" and (.findings | type) == "array"' "${result}" >/dev/null 2>&1; then
  echo "::error::Invalid result schema"
  exit 1
fi

# BAD: missing fields silently become empty and pass
count="$(jq '.findings | length' "${result}" 2>/dev/null || echo 0)"
```

### Pattern: Shared Filter Tests

When a shared filter or limit changes, update the regression suite that clips
and validates sample results instead of duplicating expectations in workflows.

---

## Reusable Workflow Contracts

### Pattern: Thin Caller Wrapper

```yaml
# GOOD: caller owns triggers, concurrency, permissions, and inputs
on:
  issue_comment:
    types: [created]
permissions: {}
concurrency:
  group: pr-review-${{ github.event.issue.number }}
  cancel-in-progress: false
jobs:
  pr-review:
    uses: ./.github/workflows/pr-review.yml
    permissions:
      actions: read
      contents: read
      pull-requests: write
    secrets:
      OPENCODE_API_KEY: ${{ secrets.OPENCODE_API_KEY }}
```

### Pattern: Nested Self-Reference

```yaml
# GOOD: resolves to the same Sanet.Forge commit as the calling workflow
uses: $/.github/workflows/pr-review-remediation.yml

# BAD: a mutable ref can drift from the calling workflow revision
uses: anton-makarevich/Sanet.Forge/.github/workflows/pr-review-remediation.yml@main
```

### Anti-Pattern: Triggers Inside Reusable Workflow

```yaml
# BAD: callers own triggers; reusable workflows must use workflow_call
on:
  pull_request:
  workflow_call:
```

## Review Questions

**Trust**
- Can untrusted input reach a shell, credential, or write operation?
- Does a privileged job check out or execute PR code?

**Shell/jq**
- What happens when an API call fails, returns empty, or returns wrong types?
- Are variables quoted and failures propagated?

**Contract**
- Did inputs/outputs/secrets or required paths change without docs and
  compatibility checks?
- Does the caller stay thin while the reusable workflow owns behavior?
