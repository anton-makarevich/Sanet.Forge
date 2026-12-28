# Sanet.Forge

Shared GitHub Actions automation and reusable workflows for Sanet repositories.

The workflows here are `workflow_call` reusable workflows. Consuming
repositories keep their own event triggers (`on:`), concurrency rules, branch
filters, and thin caller jobs that grant permissions and pass secrets. Workflow
logic lives in this repository so it does not need to be copied and maintained
per project.

## Reusable workflows

| Workflow | Purpose |
| --- | --- |
| `.github/workflows/opencode.yml` | Interactive owner `/oc` implementation agent on issues and pull requests |
| `.github/workflows/pr-review.yml` | Automatic and maintainer-requested `/code-review` PR review with inline PR reviews |
| `.github/workflows/pr-review-fork-notice.yml` | Sticky notice explaining how maintainers can request review on fork PRs |
| `.github/workflows/pr-review-remediation.yml` | Reusable remediation agent for verified PR review findings |
| `.github/workflows/pr-review-remediation-trigger.yml` | Opt-in `/remediate-review` command resolver that validates a review result and invokes remediation |
| `.github/workflows/coverage-comment.yml` | Cocodif diff-coverage sticky comment and coverage-agent trigger |
| `.github/workflows/test-coverage-agent.yml` | Reusable test coverage agent that adds meaningful xUnit tests for uncovered diff lines |
| `.github/workflows/pr-version-check.yml` | Reusable version gate that fails when a PR does not bump the declared version |

## Self-trigger workflows

Sanet.Forge uses its own shared workflows for this repository through thin
wrapper workflows that own triggers, concurrency, permissions, and
repository-specific inputs:

| Workflow | Trigger |
| --- | --- |
| `.github/workflows/opencode-trigger.yml` | Owner `/oc` implementation agent on issues and pull requests |
| `.github/workflows/pr-review-trigger.yml` | Automatic and `/code-review` PR review |
| `.github/workflows/pr-review-fork-notice-trigger.yml` | Sticky fork PR review notice |

Coverage, remediation, and the version check are intentionally not self-triggered:
this repository has no unit tests, .NET solution/analyzer gate, or
`Directory.Build.props` for them to operate on.

## Calling a workflow

The consuming repository owns the event trigger and passes permissions,
secrets, and repository configuration inputs. For example:

```yaml
on:
  issue_comment:
    types: [created]

permissions: {}

jobs:
  review:
    uses: anton-makarevich/Sanet.Forge/.github/workflows/pr-review.yml@v1
    permissions:
      actions: read
      contents: read
      pull-requests: write
    secrets:
      OPENCODE_API_KEY: ${{ secrets.OPENCODE_API_KEY }}
    with:
      agents_md_headings: |
        ## Hard rules
        ## Conventions
        ## Commands
      readme_headings: |
        ## Target architecture
      conventions_prompt: |
        The binding repository conventions live in the trusted base-revision
        AGENTS.md and README.md, not in PR-head content.
```

Pin consuming `uses:` references to a reviewed immutable commit SHA (or
deliberately updated release tag) and change the pin when a new reusable
workflow revision is ready. Workflows that invoke another reusable workflow in
this repository use the self-reference syntax
`uses: $/.github/workflows/<file>` so the nested call resolves to the same
Sanet.Forge commit as the workflow that contains it.

Triggers, concurrency groups, trigger branch filters, and workflow lists (such
as the module workflows watched by `coverage-comment.yml`) stay in the
consuming repository because GitHub does not allow sharing event triggers.
Policy, job execution, and workflow logic live here.

## Input summary

### `opencode.yml`

- Inputs: `primary_model` (default `opencode/big-pickle`),
  `fallback_model` (default `opencode-go/deepseek-v4.1-flash`),
  `enable_avalonia_docs` (boolean, default `false`)
- Secrets: `OPENCODE_API_KEY` (required); `OPENCODE_BOT_TOKEN`,
  `RELEASE_TOKEN` (optional PATs)

### `pr-review.yml`

- Inputs: `agents_md_headings`, `readme_headings`, `conventions_prompt`
  (required); `primary_model` (default `opencode/big-pickle`),
  `fallback_model` (default `opencode-go/glm-5.3-flash`)
- Secrets: `OPENCODE_API_KEY` (required)
- Outputs: `pr_number`, `head_sha`, `base_sha` (review job) and
  `findings_count`, `has_findings`, `post_comment` (report job)
- `pr-review-fork-notice.yml` takes no inputs or secrets.
- The review job retries transient provider errors once, ships a shared result
  normalizer for known safe shape drift (for example `residual_risks` objects),
  and runs one schema-repair request on the same model when a parseable result
  still fails validation. A repair is rejected if it removes or downgrades an
  existing finding. The canonical result schema is staged from the pinned
  Sanet.Forge workflow revision, so consumers do not need to add it to their
  base branch before updating their workflow pin. Schema-invalid output is
  preserved as `.pr-review/result.invalid.json` in the `pr-review` artifact, and
  a concise failure reason (including pre-agent reviewer verification failures)
  is propagated to the report job, PR review, and check summary.

### `pr-version-check.yml`

- Inputs: `version_file` (default `Directory.Build.props`) and
  `version_property` (default `VersionPrefix`)
- Secrets: none. Callers keep the `pull_request` trigger, branch/path filters,
  and read-only `contents` permission.
- On `pull_request` events the comparison uses the event's immutable base
  commit (`github.event.pull_request.base.sha`); non-PR callers fall back to
  `origin/${base_ref || 'main'}`. The property is parsed as XML, and later
  declarations override earlier ones.

### `pr-review-remediation-trigger.yml` / `pr-review-remediation.yml`

- Inputs: `solution_file` (required); `android_project`, `browser_project`,
  `ios_project`, `skills_hint` (optional); `enable_avalonia_docs` (boolean,
  default `false`); `primary_model`, `fallback_model` (optional defaults).
  `browser_project` accepts one or more newline-separated browser project
  paths: a single path keeps working unchanged, and when any configured path is
  touched validation builds every configured browser project.
- Secrets: `OPENCODE_API_KEY` (required); `OPENCODE_BOT_TOKEN`,
  `RELEASE_TOKEN` (optional PATs)
- The remediation workflow additionally accepts `pr_number`, `head_sha`,
  `review_run_id`, `review_artifact`, and `automatic`, which the trigger
  resolves and forwards.
- `enable_avalonia_docs: true` adds the `avalonia-docs` remote MCP server to
  the generated remediation `opencode.json`, mirroring `opencode.yml`.

### `coverage-comment.yml`

- Permissions: callers must grant `actions: read`, `contents: write`,
  `pull-requests: write`, and `statuses: write` to the shared coverage workflow
  job. `statuses: write` is required for the advisory
  `coverage/test-coverage-agent` commit status on the PR head; branch
  protection does not need to require it.
- Inputs: `module_workflow_regex` (regex alternation of module workflow file
  basenames without `.yml`), `instrumented_source_regex` (regex alternation of
  `src/` directory names), `cocodif_include` (comma-separated Cocodif
  `--include` globs), and optional `agent_restart_paths` (newline- or
  comma-separated repository-relative glob patterns whose changes restart the
  coverage agent on a new PR head; when empty, defaults to `src/` directories
  matched by `instrumented_source_regex`)
- Secrets: `OPENCODE_API_KEY`, `OPENCODE_BOT_TOKEN`, `RELEASE_TOKEN` (forwarded
  to the coverage agent when a report is produced)
- `test-coverage-agent.yml` accepts `pr_number`, `head_sha`, `base_sha`,
  `report_artifact`, optional `agent_restart_paths` and
  `instrumented_source_regex`, and the same three secrets.
- When the agent is runnable it posts a `pending`
  `coverage/test-coverage-agent` commit status and creates the
  `test-coverage-agent` sticky comment with a workflow run link, then updates
  that same comment through generation, validation, publishing, and the final
  report. Expected no-op skips (for example no coverage gaps, a fork, or a
  previous agent commit) finish with a `success` status described as
  `Skipped: ...` because commit statuses have no neutral state. Failures and
  draft stacked PRs created after failed validation finish as `failure`.
  Stale report runs do not publish a status or replace the comment. If a
  runnable run already posted `pending`, a superseded head retires that pending
  status without replacing the comment, and a base-only move finalizes the
  unchanged head as a skipped run without publishing stale coverage results.
- If a PR head moves while only paths outside `agent_restart_paths` change
  (for example `Directory.Build.props`) and the report base is unchanged, an
  existing open stacked candidate for that base is reused and duplicate agent
  runs are skipped. If the head moves during
  validation, the validated candidate is retargeted onto the new head instead
  of being discarded. A skipped publish due to a moved head/base emits a
  `::warning::` annotation, a step summary with both SHAs, and the preserved
  `test-coverage-result` artifact name/id for recovery.

## Shared tooling (`mise.toml`)

Shared dependencies and commands live in this repository's `mise.toml`:

- Tools: `gh`, `jq`, `uv`, `yq`.
- Tasks: `install-opencode`, `install-skills`, `install-serena`,
  `update-serena`, `install-cocodif`, `review-result-clip`,
  `review-result-validate`, `test-review-result`, `test-pr-review`,
  `test-opencode-publish`, `test-coverage-agent`, and `validate-workflows`.

Reusable workflows check out Sanet.Forge at the pinned workflow revision using
`job.workflow_repository` / `job.workflow_sha` and invoke these tasks from that
checkout, so consuming repositories do not need to duplicate shared dependency
versions or shared commands in their own `mise.toml`. Locally, run `mise install`
and then any task with `mise run <task>`.

## Repository contract

These reusable workflows expect the consuming repository to provide the
repo-local pieces they operate on:

- `mise.toml` repo-local tasks: `install-skills` (agent workflows) and
  `analyzer-gate` (remediation validation). Shared tasks such as
  `install-opencode`, `install-serena`, and `install-cocodif` come from
  Sanet.Forge's `mise.toml`. This repository provides its own `install-skills`
  task for the self-triggered agent workflows; `analyzer-gate` is not needed
  because remediation is not self-triggered here.
- `AGENTS.md` and repository-local `AGENTS.md`/`Directory.Build.props`
  conventions, plus the headings passed via `agents_md_headings` and
  `readme_headings`. `test-coverage-agent.yml` also requires a trusted
  `tests/AGENTS.md` in the consuming repository's default branch; it is copied
  into the agent's trusted configuration directory with `AGENTS.md` and fails
  closed when missing.
- OpenCode definitions under `.opencode/agents/`:
  - `pr-reviewer.md`
  - `pr-review-remediation.md`
  - `test-coverage-writer.md`
- The vendored review checklist under `.opencode/skills/code-review/` and the
  `skills/generate-unit-tests` skill installed into `.agents/skills/`. The
  canonical PR result schema at
  `.opencode/skills/code-review/references/result-schema.md` is staged from the
  pinned Sanet.Forge workflow revision for every review run, so existing
  consumers do not need to add it to their base branch before updating their
  workflow pin; vendoring the same file in `.opencode/` keeps the repo-local
  reviewer instructions self-contained.
- A solution file and .NET projects matching the inputs passed by the caller
  (`solution_file` and the optional platform project paths for remediation).
- A version props file and property matching `pr-version-check.yml` inputs
  (default: `Directory.Build.props` / `VersionPrefix`).

The agent definitions, skills, and repository instructions remain repo-local:
their content differs between projects even though the workflow mechanics are
shared. Shared review-result filters and limits live in this repository under
`tools/review-result/` and are used by the workflow's own checkout.

## Required secrets

- `OPENCODE_API_KEY` — required by all OpenCode agent workflows.
- `OPENCODE_BOT_TOKEN` (preferred) or `RELEASE_TOKEN` — PAT with **Contents**
  write, **Pull requests** write, and **Workflows** read/write where the agent
  may push workflow files. It is needed for publishing branches/stacked PRs so
  the published commits can trigger CI.
- The PR review workflow uses the built-in `GITHUB_TOKEN` with scoped
  permissions and does not need a PAT.

Never commit secrets. Configure them as repository or organization secrets in
each consuming repository (or at the organization level where appropriate).

## Validation

Workflow files are plain YAML and can be checked locally:

```bash
mise run validate-workflows
```

The shared clipping and validation and OpenCode publish/report logic have
their own regression checks:

```bash
mise run test-review-result
mise run test-pr-review
mise run test-opencode-publish
mise run test-coverage-agent
```

The OpenCode publish regression test extracts the `publish` and
`Report the result` shell blocks from `.github/workflows/opencode.yml` with
`yq` and runs them against local `git`, `gh`, and `sleep` stubs. The coverage
agent regression test similarly runs the triage, report, and publish scripts
against a local git remote and `gh` stubs.

## License

MIT — see [LICENSE](LICENSE).
