"""Regression tests for the test coverage agent workflow scripts.

The triage and publish shell blocks are read from
.github/workflows/test-coverage-agent.yml with yq and executed against local
git repositories and `gh` stubs. No credentials or network access are involved.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "test-coverage-agent.yml"

BASE_SHA = "a" * 40
HEAD_SHA = "b" * 40
NEW_HEAD_SHA = "c" * 40
CANDIDATE_SHA = "d" * 40

TRIAGE_REPORT = "# Diff Coverage\n\n- **Files with gaps**: 1\n"

GH_STUB = r'''#!/usr/bin/env bash
printf 'gh %s\n' "$*" >> "$STUB_LOG"
if [ "$1" = "pr" ]; then
  case "$2" in
    create)
      if [ "${STUB_PR_CREATE_FAIL:-0}" = "1" ]; then
        printf 'forced pr create failure\n' >&2
        exit 1
      fi
      printf '%s\n' "${STUB_PR_URL:-https://github.com/owner/repo/pull/77}" ;;
  esac
  exit 0
fi
if [ "$1" != "api" ]; then
  exit 0
fi
shift
include=false
jq_expr=""
endpoint=""
while [ $# -gt 0 ]; do
  case "$1" in
    --include) include=true; shift ;;
    --jq) jq_expr="$2"; shift 2 ;;
    --method) shift 2 ;;
    -f|-F) shift 2 ;;
    --paginate|--slurp) shift ;;
    *)
      if [ -z "$endpoint" ]; then endpoint="$1"; fi
      shift
      ;;
  esac
done
if [ "$endpoint" = "repos/owner/repo" ] && [ "$include" = true ]; then
  printf 'HTTP/2.0 200 OK\r\nX-OAuth-Scopes: repo\r\n\r\n{}'
  exit 0
fi
safe="$(printf '%s' "$endpoint" | sed 's#[^A-Za-z0-9._-]#_#g')"
fixture="${STUB_DIR}/${safe}.json"
if [ ! -f "$fixture" ]; then
  printf 'missing fixture for %s (%s)\n' "$endpoint" "$safe" >&2
  exit 1
fi
if [ -n "$jq_expr" ]; then
  jq -r "$jq_expr" "$fixture"
else
  cat "$fixture"
fi
'''

NEW_TEST_PATCH = """diff --git a/tests/App/NewTests.cs b/tests/App/NewTests.cs
new file mode 100644
--- /dev/null
+++ b/tests/App/NewTests.cs
@@ -0,0 +1,2 @@
+namespace App.Tests;
+public class NewTests {}
"""


def yq(expression: str) -> str:
    result = subprocess.run(
        ["yq", expression, str(WORKFLOW)],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def fixture_key(endpoint: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", endpoint)


def outputs(path: pathlib.Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    return dict(
        line.split("=", 1)
        for line in path.read_text(encoding="utf-8").splitlines()
        if "=" in line
    )


class CoverageWorkflowTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if shutil.which("yq") is None:
            raise RuntimeError(
                "yq is required to extract the workflow scripts; run `mise install`"
            )
        if shutil.which("jq") is None:
            raise RuntimeError(
                "jq is required by the workflow scripts; run `mise install`"
            )
        cls.triage_script = yq(
            '.jobs.triage.steps[] | select(.id == "ctx") | .run'
        )
        cls.publish_script = yq(
            '.jobs.publish.steps[] | select(.id == "publish") | .run'
        )
        cls.report_script = yq(
            '.jobs.report.steps[] | select(.id == "build") | .run'
        )
        cls.verify_script = yq(
            '.jobs.report.steps[] | select(.id == "verify") | .run'
        )

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="coverage-agent-")
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.stubs = self.root / "stubs"
        self.stubs.mkdir()
        self.log = self.root / "stub.log"
        self.output = self.root / "github_output"
        self.summary = self.root / "github_summary"

        gh_path = self.bin / "gh"
        gh_path.write_text(GH_STUB, encoding="utf-8", newline="\n")
        gh_path.chmod(0o755)

    def set_fixture(self, endpoint: str, data: object) -> None:
        (self.stubs / f"{fixture_key(endpoint)}.json").write_text(
            json.dumps(data), encoding="utf-8"
        )

    def base_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "PATH": f"{self.bin}{os.pathsep}{env.get('PATH', '')}",
                "HOME": str(self.root),
                "GITHUB_OUTPUT": str(self.output),
                "GITHUB_STEP_SUMMARY": str(self.summary),
                "GITHUB_REPOSITORY": "owner/repo",
                "STUB_DIR": str(self.stubs),
                "STUB_LOG": str(self.log),
            }
        )
        return env

    def run_script(
        self,
        script: str,
        env: dict[str, str],
        cwd: pathlib.Path | None = None,
    ):
        script_path = self.root / "script.sh"
        script_path.write_text(script, encoding="utf-8", newline="\n")
        bash = shutil.which("bash") or "bash"
        return subprocess.run(
            [bash, str(script_path)],
            env=env,
            capture_output=True,
            text=True,
            cwd=cwd or self.root,
        )

    def stub_log(self) -> str:
        return self.log.read_text(encoding="utf-8") if self.log.is_file() else ""


class TriageScriptTests(CoverageWorkflowTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.report = self.root / "cocodif-report.md"
        self.report.write_text(TRIAGE_REPORT, encoding="utf-8")
        self.candidate_base = "1" * 40
        self.set_fixture(
            "repos/owner/repo/pulls/42",
            {
                "state": "open",
                "head": {
                    "ref": "feature",
                    "sha": NEW_HEAD_SHA,
                    "repo": {"full_name": "owner/repo"},
                },
                "base": {"ref": "main", "sha": BASE_SHA},
            },
        )
        self.set_fixture(
            f"repos/owner/repo/commits/{NEW_HEAD_SHA}",
            {
                "commit": {"message": "chore: bump version"},
                "parents": [{"sha": HEAD_SHA}],
            },
        )
        self.set_fixture(
            f"repos/owner/repo/commits/{CANDIDATE_SHA}",
            {
                "commit": {
                    "message": "test: add unit tests\n\nAgent: test-coverage-agent\n"
                    f"Coverage-Base: {BASE_SHA}"
                },
                "parents": [{"sha": self.candidate_base}],
            },
        )
        self.set_fixture(
            f"repos/owner/repo/commits/{HEAD_SHA}",
            {
                "commit": {"message": "feat: source change"},
                "parents": [{"sha": BASE_SHA}],
            },
        )
        self.set_fixture(
            "repos/owner/repo/pulls",
            [
                {
                    "number": 9,
                    "updated_at": "2026-01-01T00:00:00Z",
                    "head": {
                        "ref": f"agent/pr-42-coverage-{self.candidate_base[:7]}",
                        "sha": CANDIDATE_SHA,
                        "repo": {"full_name": "owner/repo"},
                    },
                }
            ],
        )
        self.set_compare(
            self.candidate_base,
            NEW_HEAD_SHA,
            {"filename": "Directory.Build.props", "status": "modified"},
        )

    def set_compare(
        self,
        old: str,
        new: str,
        *files: dict[str, str],
        status: str = "ahead",
        behind_by: int = 0,
    ) -> None:
        self.set_fixture(
            f"repos/owner/repo/compare/{old}...{new}",
            {
                "status": status,
                "behind_by": behind_by,
                "files": list(files),
            },
        )

    def triage_env(self, **overrides: str) -> dict[str, str]:
        env = self.base_env()
        env.update(
            {
                "NUMBER": "42",
                "REPORT_SHA": NEW_HEAD_SHA,
                "REPORT_BASE_SHA": BASE_SHA,
                "REPORT_FILE": str(self.report),
                "AGENT_RESTART_PATHS": "src/**",
                "INSTRUMENTED_SOURCE_REGEX": "App",
                "STUB_PR_URL": "https://github.com/owner/repo/pull/77",
            }
        )
        env.update(overrides)
        return env

    def test_reuses_candidate_when_head_moves_outside_restart_paths(self) -> None:
        result = self.run_script(self.triage_script, self.triage_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["runnable"], "false")
        self.assertIn("reusing the existing candidate", result.stdout)
        self.assertIn("::notice::", result.stdout)

    def test_restarts_agent_when_head_touches_restart_path(self) -> None:
        self.set_compare(
            self.candidate_base,
            NEW_HEAD_SHA,
            {"filename": "src/App/Foo.cs", "status": "modified"},
        )
        result = self.run_script(self.triage_script, self.triage_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs(self.output)["runnable"], "true")
        self.assertIn("Coverage gaps reported", result.stdout)

    def test_fails_closed_when_comparison_is_not_forward(self) -> None:
        self.set_compare(
            self.candidate_base,
            NEW_HEAD_SHA,
            {"filename": "Directory.Build.props", "status": "modified"},
            status="diverged",
        )
        result = self.run_script(self.triage_script, self.triage_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs(self.output)["runnable"], "true")

    def test_fails_closed_when_comparison_may_be_truncated(self) -> None:
        self.set_compare(
            self.candidate_base,
            NEW_HEAD_SHA,
            *[
                {"filename": f"docs/file-{index}.md", "status": "added"}
                for index in range(300)
            ],
        )
        result = self.run_script(self.triage_script, self.triage_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs(self.output)["runnable"], "true")

    def test_reuses_candidate_for_exact_head(self) -> None:
        self.set_fixture(
            f"repos/owner/repo/commits/{CANDIDATE_SHA}",
            {
                "commit": {
                    "message": "test: add unit tests\n\nAgent: test-coverage-agent\n"
                    f"Coverage-Base: {BASE_SHA}"
                },
                "parents": [{"sha": NEW_HEAD_SHA}],
            },
        )
        result = self.run_script(self.triage_script, self.triage_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs(self.output)["runnable"], "false")
        self.assertIn("already open", result.stdout)

    def test_restarts_agent_when_candidate_report_base_is_missing_or_stale(self) -> None:
        for message in (
            "test: add unit tests\n\nAgent: test-coverage-agent",
            "test: add unit tests\n\nAgent: test-coverage-agent\n"
            f"Coverage-Base: {'f' * 40}",
        ):
            with self.subTest(message=message):
                self.output.unlink(missing_ok=True)
                self.set_fixture(
                    f"repos/owner/repo/commits/{CANDIDATE_SHA}",
                    {
                        "commit": {"message": message},
                        "parents": [{"sha": NEW_HEAD_SHA}],
                    },
                )
                result = self.run_script(self.triage_script, self.triage_env())
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(outputs(self.output)["runnable"], "true")

    def test_default_filter_uses_instrumented_source_regex(self) -> None:
        self.set_compare(
            self.candidate_base,
            NEW_HEAD_SHA,
            {"filename": "src/App/Foo.cs", "status": "modified"},
        )
        env = self.triage_env(
            AGENT_RESTART_PATHS="",
            INSTRUMENTED_SOURCE_REGEX="App|Other",
        )
        result = self.run_script(self.triage_script, env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs(self.output)["runnable"], "true")

        self.output.unlink(missing_ok=True)
        self.set_compare(
            self.candidate_base,
            NEW_HEAD_SHA,
            {"filename": "Directory.Build.props", "status": "modified"},
        )
        result = self.run_script(self.triage_script, env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs(self.output)["runnable"], "false")

    def test_no_coverage_gaps_skip_outputs_terminal_skip_summary(self) -> None:
        self.report.write_text(
            "# Diff Coverage\n\n- **Files with gaps**: 0\n", encoding="utf-8"
        )
        result = self.run_script(self.triage_script, self.triage_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["runnable"], "false")
        self.assertEqual(data["skip_summary"], "Skipped: no coverage gaps")
        self.assertEqual(data["head_sha"], NEW_HEAD_SHA)
        self.assertEqual(data["base_sha"], BASE_SHA)

    def test_stale_report_keeps_captured_report_revisions(self) -> None:
        result = self.run_script(
            self.triage_script,
            self.triage_env(REPORT_SHA=HEAD_SHA),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["runnable"], "false")
        self.assertEqual(data["skip_summary"], "Skipped: stale coverage report")
        self.assertEqual(data["head_sha"], HEAD_SHA)
        self.assertEqual(data["base_sha"], BASE_SHA)


class ReportScriptTests(CoverageWorkflowTestBase):
    def report_env(self, **overrides: str) -> dict[str, str]:
        env = self.base_env()
        env.update(
            {
                "TRIAGE_RESULT": "success",
                "BASE_MOVED": "false",
                "RUNNABLE": "true",
                "SKIP_REASON": "",
                "SKIP_SUMMARY": "",
                "HEAD_SHA": NEW_HEAD_SHA,
                "WRITE_RESULT": "success",
                "VALIDATE_RESULT": "success",
                "PUBLISH_RESULT": "success",
                "HAS_CHANGES": "true",
                "PR_URL": "https://github.com/owner/repo/pull/123",
                "STACKED_PR_NUMBER": "123",
                "AGENT_BRANCH": "agent/pr-42-coverage-abcdef0",
                "PR_IS_DRAFT": "false",
                "PUBLISH_SHA": "",
                "PUBLISH_SKIPPED": "false",
                "PUBLISH_SKIP_REASON": "",
                "PUBLISH_ERROR": "",
                "CANDIDATE_ARTIFACT_ID": "",
                "SOURCE_HEAD_REF": "feature",
                "AGENT_MODEL": "opencode/big-pickle",
                "RUN_URL": "https://github.com/owner/repo/actions/runs/555",
                "REPO": "owner/repo",
            }
        )
        env.update(overrides)
        return env

    def test_ready_stacked_pr_sets_success_status(self) -> None:
        result = self.run_script(self.report_script, self.report_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["status_state"], "success")
        self.assertEqual(
            data["status_description"],
            "Stacked PR #123 created; validation passed",
        )
        comment = (self.root / "comment.trimmed.md").read_text(encoding="utf-8")
        self.assertIn("**Stacked PR:**", comment)
        self.assertIn("**Model:** `opencode/big-pickle`", comment)

    def test_draft_stacked_pr_after_failed_validation_sets_failure_status(self) -> None:
        result = self.run_script(
            self.report_script,
            self.report_env(VALIDATE_RESULT="failure", PR_IS_DRAFT="true"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["status_state"], "failure")
        self.assertEqual(
            data["status_description"], "Draft PR #123; validation failed"
        )

    def test_no_test_changes_sets_success_status(self) -> None:
        result = self.run_script(
            self.report_script,
            self.report_env(HAS_CHANGES="false", PUBLISH_RESULT="skipped"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["status_state"], "success")
        self.assertEqual(data["status_description"], "No test changes needed")

    def test_expected_skip_sets_success_status_and_skip_comment(self) -> None:
        result = self.run_script(
            self.report_script,
            self.report_env(
                RUNNABLE="false",
                SKIP_REASON="Cocodif report has no coverage gaps; nothing to do.",
                SKIP_SUMMARY="Skipped: no coverage gaps",
                WRITE_RESULT="skipped",
                VALIDATE_RESULT="skipped",
                PUBLISH_RESULT="skipped",
                HAS_CHANGES="",
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["status_state"], "success")
        self.assertEqual(data["status_description"], "Skipped: no coverage gaps")
        comment = (self.root / "comment.trimmed.md").read_text(encoding="utf-8")
        self.assertIn("**Skipped:** Cocodif report has no coverage gaps", comment)

    def test_base_moved_finalizes_run_as_skipped(self) -> None:
        result = self.run_script(
            self.report_script,
            self.report_env(BASE_MOVED="true", SKIP_REASON="base moved"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["status_state"], "success")
        self.assertEqual(
            data["status_description"], "Skipped: base changed during run"
        )
        comment = (self.root / "comment.trimmed.md").read_text(encoding="utf-8")
        self.assertIn("The pull request base changed during the run", comment)

    def test_triage_failure_finalizes_as_failure(self) -> None:
        result = self.run_script(
            self.report_script,
            self.report_env(
                TRIAGE_RESULT="failure",
                WRITE_RESULT="skipped",
                VALIDATE_RESULT="skipped",
                PUBLISH_RESULT="skipped",
                HAS_CHANGES="",
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["status_state"], "failure")
        self.assertEqual(data["status_description"], "Coverage agent setup failed")

    def set_pull(
        self, *, state: str, head: str, base: str
    ) -> None:
        self.set_fixture(
            "repos/owner/repo/pulls/42",
            {
                "state": state,
                "head": {"sha": head, "ref": "feature", "repo": {"full_name": "owner/repo"}},
                "base": {"sha": base, "ref": "main"},
            },
        )

    def verify_env(self, **overrides: str) -> dict[str, str]:
        env = self.base_env()
        env.update(
            {
                "PR_NUMBER": "42",
                "ORIGINAL_HEAD_SHA": NEW_HEAD_SHA,
                "EXPECTED_HEAD_SHA": NEW_HEAD_SHA,
                "EXPECTED_BASE_SHA": BASE_SHA,
                "PENDING_STATUS": "true",
            }
        )
        env.update(overrides)
        return env

    def test_verify_allows_current_pr(self) -> None:
        self.set_pull(state="open", head=NEW_HEAD_SHA, base=BASE_SHA)
        result = self.run_script(self.verify_script, self.verify_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["publish"], "true")
        self.assertEqual(data["head_sha"], NEW_HEAD_SHA)
        self.assertEqual(data["base_moved"], "false")

    def test_verify_retires_original_head_after_retarget(self) -> None:
        self.set_pull(state="open", head=NEW_HEAD_SHA, base=BASE_SHA)
        result = self.run_script(
            self.verify_script,
            self.verify_env(ORIGINAL_HEAD_SHA=HEAD_SHA),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["publish"], "true")
        self.assertEqual(data["head_sha"], NEW_HEAD_SHA)
        self.assertEqual(data["retire_head_sha"], HEAD_SHA)

    def test_verify_finalizes_base_only_move_when_pending_started(self) -> None:
        self.set_pull(state="open", head=NEW_HEAD_SHA, base=HEAD_SHA)
        result = self.run_script(self.verify_script, self.verify_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["publish"], "true")
        self.assertEqual(data["base_moved"], "true")

    def test_verify_rejects_stale_base_when_no_pending_started(self) -> None:
        self.set_pull(state="open", head=NEW_HEAD_SHA, base=HEAD_SHA)
        result = self.run_script(
            self.verify_script,
            self.verify_env(PENDING_STATUS="false"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["publish"], "false")
        self.assertEqual(data["retire_head_sha"], "")

    def test_verify_retires_pending_head_without_comment_when_head_moved(self) -> None:
        self.set_pull(state="open", head=HEAD_SHA, base=BASE_SHA)
        result = self.run_script(self.verify_script, self.verify_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["publish"], "false")
        self.assertEqual(data["retire_head_sha"], NEW_HEAD_SHA)

    def test_verify_stale_report_does_not_publish_or_retire(self) -> None:
        self.set_pull(state="open", head=NEW_HEAD_SHA, base=BASE_SHA)
        result = self.run_script(
            self.verify_script,
            self.verify_env(
                ORIGINAL_HEAD_SHA=HEAD_SHA,
                EXPECTED_HEAD_SHA=HEAD_SHA,
                PENDING_STATUS="false",
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["publish"], "false")
        self.assertEqual(data["retire_head_sha"], "")


class WorkflowVisibilityContractTests(unittest.TestCase):
    def yq_json(self, expression: str, path: pathlib.Path = WORKFLOW) -> str:
        result = subprocess.run(
            ["yq", "-o=json", expression, str(path)],
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    def test_untrusted_jobs_do_not_gain_write_permissions(self) -> None:
        self.assertEqual(
            json.loads(self.yq_json(".jobs.write_tests.permissions")),
            {"actions": "read", "contents": "read"},
        )
        self.assertEqual(
            json.loads(self.yq_json(".jobs.validate.permissions")),
            {"actions": "read", "contents": "read"},
        )

    def test_status_writers_have_statuses_write(self) -> None:
        for job in ("triage", "report"):
            with self.subTest(job=job):
                permissions = json.loads(
                    self.yq_json(f".jobs.{job}.permissions")
                )
                self.assertEqual(permissions.get("statuses"), "write")
        coverage = REPO_ROOT / ".github" / "workflows" / "coverage-comment.yml"
        permissions = json.loads(
            self.yq_json(".jobs.trigger-coverage-agent.permissions", coverage)
        )
        self.assertEqual(permissions.get("statuses"), "write")


class PublishScriptTests(CoverageWorkflowTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.workspace = self.root / "workspace"
        self.remote = self.root / "origin.git"
        self.workspace.mkdir()
        self.runner = self.root / "runner"
        self.result = self.runner / "test-coverage-result"
        self.result.mkdir(parents=True)

        self.git(self.root, "init", "--bare", str(self.remote))
        self.git(self.workspace, "init", "-b", "main")
        self.git(self.workspace, "config", "user.name", "Test User")
        self.git(self.workspace, "config", "user.email", "test@example.com")
        (self.workspace / "src" / "App").mkdir(parents=True)
        (self.workspace / "tests" / "App").mkdir(parents=True)
        (self.workspace / "Directory.Build.props").write_text(
            "<Project><PropertyGroup><Version>1</Version></PropertyGroup></Project>\n",
            encoding="utf-8",
        )
        (self.workspace / "src" / "App" / "Foo.cs").write_text(
            "namespace App; public class Foo {}\n", encoding="utf-8"
        )
        (self.workspace / "tests" / "App" / "FooTests.cs").write_text(
            "namespace App.Tests; public class FooTests {}\n", encoding="utf-8"
        )
        self.git(self.workspace, "add", "-A")
        self.git(self.workspace, "commit", "-m", "base")
        self.base_sha = self.git(self.workspace, "rev-parse", "HEAD")

        self.git(self.workspace, "checkout", "-b", "feature")
        (self.workspace / "src" / "App" / "Foo.cs").write_text(
            "namespace App; public class Foo { public int Value => 1; }\n",
            encoding="utf-8",
        )
        self.git(self.workspace, "add", "-A")
        self.git(self.workspace, "commit", "-m", "feat: source change")
        self.head_before = self.git(self.workspace, "rev-parse", "HEAD")

        (self.workspace / "Directory.Build.props").write_text(
            "<Project><PropertyGroup><Version>2</Version></PropertyGroup></Project>\n",
            encoding="utf-8",
        )
        self.git(self.workspace, "add", "-A")
        self.git(self.workspace, "commit", "-m", "chore: bump version")
        self.new_head = self.git(self.workspace, "rev-parse", "HEAD")

        self.git(self.workspace, "checkout", "main")
        self.git(self.workspace, "remote", "add", "origin", str(self.remote))
        self.git(self.workspace, "push", "origin", "main", "feature")

        (self.result / "changes.patch").write_text(
            NEW_TEST_PATCH, encoding="utf-8", newline="\n"
        )
        (self.result / "subject.txt").write_text(
            "test: add tests for App\n", encoding="utf-8"
        )
        (self.result / "summary.md").write_text(
            "Added coverage tests.\n", encoding="utf-8"
        )

        self.set_fixture(
            "repos/owner/repo/pulls/42",
            {
                "state": "open",
                "head": {"sha": self.new_head, "ref": "feature"},
                "base": {"sha": self.base_sha, "ref": "main"},
            },
        )
        self.set_fixture(
            "repos/owner/repo/compare/"
            f"{self.head_before}...{self.new_head}",
            {
                "status": "ahead",
                "behind_by": 0,
                "files": [{"filename": "Directory.Build.props", "status": "modified"}],
            },
        )
        self.set_fixture(
            "repos/owner/repo/actions/runs/555/artifacts?name=test-coverage-result",
            {"artifacts": [{"id": 98765}]},
        )
        self.set_fixture("repos/owner/repo/pulls", [])
        self.set_fixture(
            "user",
            {
                "login": "tester",
                "name": "Test User",
                "email": "",
                "id": 42,
                "created_at": "2020-01-01T00:00:00Z",
            },
        )

    @staticmethod
    def git(cwd: pathlib.Path, *args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    def publish_env(self, **overrides: str) -> dict[str, str]:
        env = self.base_env()
        env.update(
            {
                "RUNNER_TEMP": str(self.runner),
                "PUSH_TOKEN": "PAT_TOKEN",
                "GH_TOKEN": "RUN_TOKEN",
                "PR_NUMBER": "42",
                "HEAD_REF": "feature",
                "HEAD_BEFORE": self.head_before,
                "BASE_SHA": self.base_sha,
                "SOURCE_URL": "https://github.com/owner/repo/pull/42",
                "VALIDATE_RESULT": "success",
                "RUN_URL": "https://github.com/owner/repo/actions/runs/555",
                "RUN_ID": "555",
                "STUB_PR_URL": "https://github.com/owner/repo/pull/77",
                "AGENT_RESTART_PATHS": "src/**",
                "INSTRUMENTED_SOURCE_REGEX": "App",
            }
        )
        env.update(overrides)
        return env

    def test_publish_step_receives_restart_filter_inputs(self) -> None:
        self.assertEqual(
            yq(
                '.jobs.publish.steps[] | select(.id == "publish") '
                "| .env.AGENT_RESTART_PATHS"
            ),
            "${{ inputs.agent_restart_paths }}",
        )
        self.assertEqual(
            yq(
                '.jobs.publish.steps[] | select(.id == "publish") '
                "| .env.INSTRUMENTED_SOURCE_REGEX"
            ),
            "${{ inputs.instrumented_source_regex }}",
        )

    def test_retargets_candidate_onto_non_restart_head_move(self) -> None:
        result = self.run_script(
            self.publish_script, self.publish_env(), cwd=self.workspace
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["skipped"], "false")
        self.assertEqual(data["pr_number"], "77")
        self.assertEqual(data["artifact_id"], "98765")
        self.assertEqual(data["target_head_sha"], self.new_head)
        expected_branch = f"agent/pr-42-coverage-{self.new_head[:7]}"
        self.assertEqual(data["agent_branch"], expected_branch)
        self.assertIn("retargeting the validated candidate", result.stdout)

        remote_parent = self.git(
            self.remote, "rev-parse", f"refs/heads/{expected_branch}^"
        )
        self.assertEqual(remote_parent, self.new_head)
        remote_message = self.git(
            self.remote, "log", "-1", "--pretty=%B", f"refs/heads/{expected_branch}"
        )
        self.assertIn("Agent: test-coverage-agent", remote_message)
        self.assertIn(f"Coverage-Base: {self.base_sha}", remote_message)

        pr_body = (
            self.runner / "test-coverage-agent-pr-body.md"
        ).read_text(encoding="utf-8")
        self.assertIn("Candidate retargeted", pr_body)
        log = self.stub_log()
        self.assertIn(f"--base feature --head {expected_branch}", log)

    def test_exports_retargeted_head_before_pr_creation_fails(self) -> None:
        result = self.run_script(
            self.publish_script,
            self.publish_env(STUB_PR_CREATE_FAIL="1"),
            cwd=self.workspace,
        )
        self.assertNotEqual(result.returncode, 0)
        data = outputs(self.output)
        self.assertEqual(data["target_head_sha"], self.new_head)
        self.assertIn("stacked pull request could not be created", data["publish_error"])

    def test_skips_and_warns_when_head_move_touches_restart_path(self) -> None:
        self.set_fixture(
            "repos/owner/repo/compare/"
            f"{self.head_before}...{self.new_head}",
            {
                "status": "ahead",
                "behind_by": 0,
                "files": [{"filename": "src/App/Foo.cs", "status": "modified"}],
            },
        )
        result = self.run_script(
            self.publish_script, self.publish_env(), cwd=self.workspace
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = outputs(self.output)
        self.assertEqual(data["skipped"], "true")
        self.assertIn("agent_restart_paths", data["skip_reason"])
        self.assertEqual(data["artifact_id"], "98765")
        self.assertIn(
            "::warning title=Coverage candidate was not published::", result.stdout
        )
        summary = self.summary.read_text(encoding="utf-8")
        self.assertIn("Coverage candidate was not published", summary)
        self.assertIn(self.head_before, summary)
        self.assertIn(self.new_head, summary)
        self.assertIn("98765", summary)
        log = self.stub_log()
        self.assertNotIn("pr create", log)
        self.assertNotIn("pr edit", log)
        expected_branch = f"agent/pr-42-coverage-{self.new_head[:7]}"
        check = subprocess.run(
            ["git", "--git-dir", str(self.remote), "show-ref", "--verify",
             f"refs/heads/{expected_branch}"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(check.returncode, 0)

    def test_does_not_close_maintainer_edited_stale_pr(self) -> None:
        maintainer_sha = "e" * 40
        self.set_fixture(
            "repos/owner/repo/pulls",
            [
                {
                    "number": 12,
                    "head": {"sha": maintainer_sha},
                }
            ],
        )
        self.set_fixture(
            f"repos/owner/repo/commits/{maintainer_sha}",
            {
                "commit": {"message": "maintainer: adjust tests"},
                "parents": [{"sha": self.head_before}],
            },
        )
        self.set_fixture(
            "repos/owner/repo/compare/"
            f"{self.head_before}...{self.new_head}",
            {
                "status": "ahead",
                "behind_by": 0,
                "files": [{"filename": "src/App/Foo.cs", "status": "modified"}],
            },
        )
        result = self.run_script(
            self.publish_script, self.publish_env(), cwd=self.workspace
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs(self.output)["skipped"], "true")
        self.assertIn("maintainer changes are preserved", result.stdout)
        self.assertNotIn("pr close 12", self.stub_log())

    def test_closes_agent_owned_stale_pr(self) -> None:
        stale_sha = "e" * 40
        self.set_fixture(
            "repos/owner/repo/pulls",
            [
                {
                    "number": 12,
                    "head": {"sha": stale_sha},
                }
            ],
        )
        self.set_fixture(
            f"repos/owner/repo/commits/{stale_sha}",
            {
                "commit": {
                    "message": "test: old candidate\n\nAgent: test-coverage-agent\n"
                    f"Coverage-Base: {self.base_sha}"
                },
                "parents": [{"sha": self.head_before}],
            },
        )
        self.set_fixture(
            "repos/owner/repo/compare/"
            f"{self.head_before}...{self.new_head}",
            {
                "status": "ahead",
                "behind_by": 0,
                "files": [{"filename": "src/App/Foo.cs", "status": "modified"}],
            },
        )
        result = self.run_script(
            self.publish_script, self.publish_env(), cwd=self.workspace
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs(self.output)["skipped"], "true")
        self.assertIn("pr close 12", self.stub_log())


if __name__ == "__main__":
    unittest.main()
