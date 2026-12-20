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

### `pr-review-remediation-trigger.yml` / `pr-review-remediation.yml`

- Inputs: `solution_file` (required); `android_project`, `browser_project`,
  `ios_project`, `skills_hint` (optional); `primary_model`,
  `fallback_model` (optional defaults)
- Secrets: `OPENCODE_API_KEY` (required); `OPENCODE_BOT_TOKEN`,
  `RELEASE_TOKEN` (optional PATs)
- The remediation workflow additionally accepts `pr_number`, `head_sha`,
  `review_run_id`, `review_artifact`, and `automatic`, which the trigger
  resolves and forwards.

### `coverage-comment.yml`

- Inputs: `module_workflow_regex` (regex alternation of module workflow file
  basenames without `.yml`), `instrumented_source_regex` (regex alternation of
  `src/` directory names), and `cocodif_include` (comma-separated Cocodif
  `--include` globs)
- Secrets: `OPENCODE_API_KEY`, `OPENCODE_BOT_TOKEN`, `RELEASE_TOKEN` (forwarded
  to the coverage agent when a report is produced)
- `test-coverage-agent.yml` accepts `pr_number`, `head_sha`, `base_sha`,
  `report_artifact`, and the same three secrets.

## Repository contract

These reusable workflows expect the consuming repository to provide the
repo-local pieces they operate on:

- `mise.toml` tasks: `install-opencode`, `install-skills`, `install-serena`,
  `install-cocodif` (coverage only), and `analyzer-gate` (remediation only).
- `AGENTS.md` and repository-local `AGENTS.md`/`Directory.Build.props`
  conventions, plus the headings passed via `agents_md_headings` and
  `readme_headings`.
- OpenCode definitions under `.opencode/agents/`:
  - `pr-reviewer.md`
  - `pr-review-remediation.md`
  - `test-coverage-writer.md`
- The vendored review checklist under `.opencode/skills/code-review/` and the
  `skills/generate-unit-tests` skill installed into `.agents/skills/`.
- The shared review-result tooling under `tools/review-result/` (`clip.jq`,
  the per-review limits/validators, and `test-clip.sh`), copied from this
  repository so the report job can clip and validate reviewer results from the
  trusted base revision.
- A solution file and .NET projects matching the inputs passed by the caller
  (`solution_file` and the optional platform project paths for remediation).

The agent definitions, skills, and repository instructions remain repo-local:
their content differs between projects even though the workflow mechanics are
shared.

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
python -c "import yaml,glob; [yaml.safe_load(open(f, encoding='utf-8')) for f in glob.glob('.github/workflows/*.yml')]"
```

The shared clipping and validation logic has its own regression check:

```bash
bash tools/review-result/test-clip.sh
```

## License

MIT — see [LICENSE](LICENSE).
