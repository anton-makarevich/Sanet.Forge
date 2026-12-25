"""Regression tests for the PR review retry/repair workflow script.

The `agent_run` shell block is read from .github/workflows/pr-review.yml with
yq and executed against a stub `opencode` CLI. No credentials and no network
access are involved.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "pr-review.yml"
TOOLS_DIR = REPO_ROOT / "tools" / "review-result"
SCHEMA_FILE = (
    REPO_ROOT
    / ".opencode"
    / "skills"
    / "code-review"
    / "references"
    / "result-schema.md"
)

PRIMARY = "opencode/big-pickle"
FALLBACK = "opencode-go/glm-5.3-flash"

SLEEP_STUB = r'''#!/usr/bin/env bash
printf 'sleep %s\n' "$*" >> "$STUB_LOG"
'''

OPENCODE_STUB = r'''#!/usr/bin/env bash
model=""
prev=""
for arg in "$@"; do
  if [ "$prev" = "--model" ]; then model="$arg"; fi
  prev="$arg"
done
kind="initial"
case "$*" in
  *"does not conform to the PR review result schema"*) kind="repair" ;;
esac
key="${model//\//_}-${kind}"
printf 'opencode model=%s kind=%s\n' "$model" "$kind" >> "$STUB_LOG"
count_file="$STUB_DIR/${key}.count"
n=1
if [ -f "$count_file" ]; then n=$(( $(cat "$count_file") + 1 )); fi
printf '%s\n' "$n" > "$count_file"
printf '%s\n' "$*" > "$STUB_DIR/${key}-${n}.prompt"
out_file="$STUB_DIR/${key}-${n}.out"
if [ -f "$out_file" ]; then cat "$out_file"; fi
result_file="$STUB_DIR/${key}-${n}.result"
if [ -f "$result_file" ]; then
  cp "$result_file" .pr-review/result.json
fi
rc_file="$STUB_DIR/${key}-${n}.rc"
if [ -f "$rc_file" ]; then exit "$(cat "$rc_file")"; fi
exit 0
'''


def valid_result() -> dict:
    return {
        "schema_version": 1,
        "summary": "Valid summary.",
        "changes": [{"file": "src/Foo.cs", "description": "Changed Foo."}],
        "findings": [],
        "residual_risks": ["src/Foo.cs: residual risk"],
    }


def schema_invalid_result(priority: str = "P1") -> dict:
    return {
        "schema_version": 1,
        "summary": "Missing recommendation.",
        "changes": [],
        "findings": [
            {
                "file": "src/Foo.cs",
                "priority": priority,
                "category": "correctness",
                "problem": "Problem.",
                "impact": "Impact.",
            }
        ],
        "residual_risks": [],
    }


def repaired_result(priority: str = "P1") -> dict:
    return {
        "schema_version": 1,
        "summary": "Missing recommendation.",
        "changes": [],
        "findings": [
            {
                "file": "src/Foo.cs",
                "priority": priority,
                "category": "correctness",
                "problem": "Problem.",
                "impact": "Impact.",
                "recommendation": "Fix it.",
            }
        ],
        "residual_risks": [],
    }


def residual_objects_result() -> dict:
    result = valid_result()
    result["findings"] = []
    result["residual_risks"] = [
        {"file": "src/Foo.cs", "risk": "risk one"},
        {"description": "risk two"},
    ]
    return result


def yq(expression: str) -> str:
    result = subprocess.run(
        ["yq", expression, str(WORKFLOW)],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


class PrReviewScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if shutil.which("yq") is None:
            raise RuntimeError(
                "yq is required to extract the workflow script; run `mise install`"
            )
        if shutil.which("jq") is None:
            raise RuntimeError(
                "jq is required by the workflow script; run `mise install`"
            )
        cls.review_script = yq(
            '.jobs.review.steps[] | select(.id == "agent_run") | .run'
        )
        cls.verdict_script = yq(
            '.jobs.report.steps[] | select(.id == "verdict") | .run'
        )

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="pr-review-")
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        self.workspace = self.root / "workspace"
        (self.workspace / ".pr-review").mkdir(parents=True)
        self.stubs = self.root / "stubs"
        self.stubs.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "stub.log"
        self.output = self.root / "github_output"

        path = self.bin / "opencode"
        path.write_text(OPENCODE_STUB, encoding="utf-8", newline="\n")
        path.chmod(0o755)
        sleep = self.bin / "sleep"
        sleep.write_text(SLEEP_STUB, encoding="utf-8", newline="\n")
        sleep.chmod(0o755)

    def configure(self, key: str, actions: list[dict]) -> None:
        for number, action in enumerate(actions, start=1):
            base = self.stubs / f"{key}-{number}"
            if "rc" in action:
                pathlib.Path(f"{base}.rc").write_text(
                    str(action["rc"]) + "\n", encoding="utf-8"
                )
            if "out" in action:
                pathlib.Path(f"{base}.out").write_text(
                    action["out"] + "\n", encoding="utf-8"
                )
            if "result" in action:
                pathlib.Path(f"{base}.result").write_text(
                    json.dumps(action["result"], indent=2) + "\n",
                    encoding="utf-8",
                )

    def run_script(self) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.update(
            {
                "PATH": f"{self.bin}{os.pathsep}{env.get('PATH', '')}",
                "HOME": str(self.root),
                "GITHUB_OUTPUT": str(self.output),
                "OPENCODE_API_KEY": "test-key",
                "PR_NUMBER": "42",
                "BASE_SHA": "a" * 40,
                "HEAD_SHA": "b" * 40,
                "PRIMARY_MODEL": PRIMARY,
                "FALLBACK_MODEL": FALLBACK,
                "CONVENTIONS_PROMPT": "Follow the repository conventions.",
                "NO_COLOR": "1",
                "REVIEW_TOOLS_DIR": str(TOOLS_DIR),
                "RESULT_SCHEMA_FILE": str(SCHEMA_FILE),
                "STUB_LOG": str(self.log),
                "STUB_DIR": str(self.stubs),
            }
        )
        script_path = self.root / "script.sh"
        script_path.write_text(self.review_script, encoding="utf-8", newline="\n")
        bash = shutil.which("bash") or "bash"
        return subprocess.run(
            [bash, str(script_path)],
            env=env,
            capture_output=True,
            text=True,
            cwd=self.workspace,
        )

    def outputs(self) -> dict[str, str]:
        if not self.output.is_file():
            return {}
        return dict(
            line.split("=", 1)
            for line in self.output.read_text(encoding="utf-8").splitlines()
            if "=" in line
        )

    def stub_log(self) -> str:
        return self.log.read_text(encoding="utf-8") if self.log.is_file() else ""

    def result(self) -> dict:
        return json.loads(
            (self.workspace / ".pr-review" / "result.json").read_text(encoding="utf-8")
        )

    def invalid_result(self) -> dict:
        return json.loads(
            (self.workspace / ".pr-review" / "result.invalid.json").read_text(
                encoding="utf-8"
            )
        )

    def prompt(self, key: str, number: int = 1) -> str:
        return (self.stubs / f"{key}-{number}.prompt").read_text(encoding="utf-8")

    # --- retry/repair behavior --------------------------------------------

    def test_fallback_result_fails_schema_and_is_repaired(self) -> None:
        primary_key = f"{PRIMARY.replace('/', '_')}-initial"
        fallback_key = f"{FALLBACK.replace('/', '_')}-initial"
        repair_key = f"{FALLBACK.replace('/', '_')}-repair"
        self.configure(primary_key, [{"rc": 1, "out": "Free usage limit reached."}])
        self.configure(fallback_key, [{"result": schema_invalid_result()}])
        self.configure(repair_key, [{"result": repaired_result()}])

        run = self.run_script()

        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.result(), repaired_result())
        result_text = (
            self.workspace / ".pr-review" / "result.json"
        ).read_text(encoding="utf-8")
        self.assertEqual(len(result_text.splitlines()), 1)
        self.assertEqual(self.invalid_result(), schema_invalid_result())
        self.assertIn("Schema repair produced a valid fallback result", run.stdout)
        self.assertNotIn("failure_reason", self.outputs())
        log = self.stub_log()
        self.assertEqual(log.count(f"opencode model={PRIMARY} kind=initial"), 1)
        self.assertEqual(log.count(f"opencode model={FALLBACK} kind=initial"), 1)
        self.assertEqual(log.count(f"opencode model={FALLBACK} kind=repair"), 1)
        repair_prompt = self.prompt(repair_key)
        self.assertIn("findings[0]", repair_prompt)
        self.assertIn("residual_risks", repair_prompt)
        self.assertIn("plain strings only", repair_prompt)
        self.assertIn("Repair ONLY", repair_prompt)
        self.assertNotIn("sleep ", log)

    def test_primary_schema_repair_avoids_fallback(self) -> None:
        primary_key = f"{PRIMARY.replace('/', '_')}-initial"
        repair_key = f"{PRIMARY.replace('/', '_')}-repair"
        self.configure(primary_key, [{"result": schema_invalid_result()}])
        self.configure(repair_key, [{"result": repaired_result()}])

        run = self.run_script()

        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.result(), repaired_result())
        self.assertEqual(self.invalid_result(), schema_invalid_result())
        log = self.stub_log()
        self.assertEqual(log.count(f"opencode model={PRIMARY} kind=initial"), 1)
        self.assertEqual(log.count(f"opencode model={PRIMARY} kind=repair"), 1)
        self.assertNotIn(f"opencode model={FALLBACK}", log)

    def test_repair_that_discards_findings_is_rejected(self) -> None:
        primary_key = f"{PRIMARY.replace('/', '_')}-initial"
        repair_key = f"{PRIMARY.replace('/', '_')}-repair"
        fallback_key = f"{FALLBACK.replace('/', '_')}-initial"
        self.configure(primary_key, [{"result": schema_invalid_result()}])
        self.configure(repair_key, [{"result": valid_result()}])
        self.configure(fallback_key, [{"result": valid_result()}])

        run = self.run_script()

        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("removed or downgraded existing findings", run.stdout)
        self.assertEqual(self.result(), valid_result())
        self.assertEqual(self.invalid_result(), schema_invalid_result())
        log = self.stub_log()
        self.assertEqual(log.count(f"opencode model={PRIMARY} kind=repair"), 1)
        self.assertEqual(log.count(f"opencode model={FALLBACK} kind=initial"), 1)

    def test_repair_that_downgrades_findings_is_rejected(self) -> None:
        primary_key = f"{PRIMARY.replace('/', '_')}-initial"
        repair_key = f"{PRIMARY.replace('/', '_')}-repair"
        fallback_key = f"{FALLBACK.replace('/', '_')}-initial"
        self.configure(primary_key, [{"result": schema_invalid_result("P1")}])
        self.configure(repair_key, [{"result": repaired_result("P2")}])
        self.configure(fallback_key, [{"result": valid_result()}])

        run = self.run_script()

        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("removed or downgraded existing findings", run.stdout)
        self.assertEqual(self.result(), valid_result())
        self.assertEqual(self.invalid_result(), schema_invalid_result("P1"))
        log = self.stub_log()
        self.assertEqual(log.count(f"opencode model={PRIMARY} kind=repair"), 1)
        self.assertEqual(log.count(f"opencode model={FALLBACK} kind=initial"), 1)

    def test_fallback_residual_risks_objects_are_normalized(self) -> None:
        primary_key = f"{PRIMARY.replace('/', '_')}-initial"
        fallback_key = f"{FALLBACK.replace('/', '_')}-initial"
        self.configure(primary_key, [{"rc": 1, "out": "Free usage limit reached."}])
        self.configure(fallback_key, [{"result": residual_objects_result()}])

        run = self.run_script()

        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual(
            result["residual_risks"],
            ["src/Foo.cs: risk one", "risk two"],
        )
        self.assertEqual(self.invalid_result(), residual_objects_result())
        log = self.stub_log()
        self.assertEqual(log.count(f"opencode model={FALLBACK} kind=initial"), 1)
        self.assertNotIn(f"opencode model={FALLBACK} kind=repair", log)

    def test_failed_repair_keeps_corrupted_output_and_reports_reason(self) -> None:
        primary_key = f"{PRIMARY.replace('/', '_')}-initial"
        fallback_key = f"{FALLBACK.replace('/', '_')}-initial"
        repair_key = f"{FALLBACK.replace('/', '_')}-repair"
        self.configure(primary_key, [{"rc": 1, "out": "Free usage limit reached."}])
        self.configure(fallback_key, [{"result": schema_invalid_result()}])
        self.configure(repair_key, [{"result": schema_invalid_result()}])

        run = self.run_script()

        self.assertEqual(run.returncode, 1)
        self.assertEqual(self.result(), schema_invalid_result())
        self.assertEqual(self.invalid_result(), schema_invalid_result())
        reason = self.outputs()["failure_reason"]
        self.assertIn("fallback result failed schema validation: findings[0]", reason)
        self.assertIn("primary model opencode/big-pickle exited with status 1", reason)
        self.assertIn("quota or usage limit", reason)
        log = self.stub_log()
        self.assertEqual(log.count(f"opencode model={PRIMARY} kind=initial"), 1)
        self.assertEqual(log.count(f"opencode model={FALLBACK} kind=initial"), 1)
        self.assertEqual(log.count(f"opencode model={FALLBACK} kind=repair"), 1)

    def test_transient_provider_failure_is_retried_once(self) -> None:
        primary_key = f"{PRIMARY.replace('/', '_')}-initial"
        self.configure(
            primary_key,
            [
                {"rc": 1, "out": "connection reset by peer"},
                {"result": valid_result()},
            ],
        )

        run = self.run_script()

        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.result(), valid_result())
        log = self.stub_log()
        self.assertEqual(log.count(f"opencode model={PRIMARY} kind=initial"), 2)
        self.assertIn("failed transiently", run.stdout)
        self.assertIn("retrying once", run.stdout)
        self.assertNotIn(f"opencode model={FALLBACK}", log)

    def test_quota_failure_is_not_retried(self) -> None:
        primary_key = f"{PRIMARY.replace('/', '_')}-initial"
        fallback_key = f"{FALLBACK.replace('/', '_')}-initial"
        self.configure(primary_key, [{"rc": 1, "out": "Free usage limit reached."}])
        self.configure(fallback_key, [{"result": valid_result()}])

        run = self.run_script()

        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.result(), valid_result())
        log = self.stub_log()
        self.assertEqual(log.count(f"opencode model={PRIMARY} kind=initial"), 1)
        self.assertNotIn("sleep ", log)

    def test_exit_zero_without_result_is_retried_once(self) -> None:
        primary_key = f"{PRIMARY.replace('/', '_')}-initial"
        self.configure(
            primary_key,
            [
                {"out": "finished without writing"},
                {"result": valid_result()},
            ],
        )

        run = self.run_script()

        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.result(), valid_result())
        log = self.stub_log()
        self.assertEqual(log.count(f"opencode model={PRIMARY} kind=initial"), 2)
        self.assertIn("exited 0 but produced no usable result", run.stdout)
        self.assertIn("retrying once", run.stdout)

    # --- report wiring -----------------------------------------------------

    def test_failure_reason_is_propagated_to_the_report_job(self) -> None:
        workflow_text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn(
            "failure_reason: ${{ steps.agent_run.outputs.failure_reason || steps.verify_reviewer.outputs.failure_reason || steps.guard_secrets.outputs.failure_reason }}",
            workflow_text,
        )
        self.assertIn(
            "REVIEW_FAILURE_REASON: ${{ needs.review.outputs.failure_reason }}",
            workflow_text,
        )
        self.assertGreaterEqual(
            self.verdict_script.count('reason="${REVIEW_FAILURE_REASON}"'), 2
        )


if __name__ == "__main__":
    unittest.main()
