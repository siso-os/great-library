"""Deterministic tests for the fail-closed CI reuse and path-aware planner."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ci_plan  # noqa: E402

REPO = "siso-os/great-library"
SHA_A = "a" * 40
SHA_B = "b" * 40


def make_run(
    run_id=101,
    *,
    event="pull_request",
    status="completed",
    conclusion="success",
    head_sha=SHA_A,
    path=ci_plan.WORKFLOW_PATH,
    repo=REPO,
    head_repo=REPO,
    run_number=10,
    run_attempt=1,
):
    return {
        "id": run_id,
        "event": event,
        "status": status,
        "conclusion": conclusion,
        "head_sha": head_sha,
        "path": path,
        "repository": {"full_name": repo},
        "head_repository": {"full_name": head_repo},
        "run_number": run_number,
        "run_attempt": run_attempt,
    }


def make_jobs(*, library="success", people_graph="success", ui_hub="success", status="completed"):
    return {
        "jobs": [
            {"name": "plan", "status": status, "conclusion": "success"},
            {"name": "library", "status": status, "conclusion": library},
            {"name": "people-graph", "status": status, "conclusion": people_graph},
            {"name": "ui-hub", "status": status, "conclusion": ui_hub},
        ]
    }


def init_git_repo(root, files_by_commit):
    """Create a real local git repository with commits and return list of commit SHAs."""
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "great-library"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "great-library@localhost.invalid"], cwd=root, check=True)
    shas = []
    for i, mapping in enumerate(files_by_commit, 1):
        for rel, action in mapping.items():
            target = root / rel
            if action is None:
                target.unlink()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(action, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", f"commit {i}"], cwd=root, check=True)
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        shas.append(sha)
    return shas


class PathClassification(unittest.TestCase):
    def test_pure_docs_and_metadata_skip_heavy_shelves(self):
        plan = ci_plan.plan_ci(
            "pull_request",
            changed_paths=["README.md", "docs/notes.md", "ECOSYSTEM.json", "site-facts.json"],
        )
        self.assertEqual(plan["mode"], "path-aware")
        self.assertFalse(plan["reused"])
        self.assertTrue(plan["library"])
        for gate in ("people-graph", "ui-hub", "declassified", "atlas-check", "books"):
            self.assertFalse(plan[gate], gate)

    def test_people_graph_change_runs_only_people_graph_and_library(self):
        for path in ("catalogs/people-graph/schema/v3/ddl/a.sql", "engines/people-graph/query_v3/run.py"):
            with self.subTest(path=path):
                plan = ci_plan.plan_ci("pull_request", changed_paths=[path])
                self.assertEqual(plan["mode"], "path-aware")
                self.assertTrue(plan["library"])
                self.assertTrue(plan["people-graph"])
                for gate in ("ui-hub", "declassified", "atlas-check", "books"):
                    self.assertFalse(plan[gate], gate)

    def test_ui_hub_change_runs_only_ui_hub_and_library(self):
        for path in ("catalogs/ui-hub/looks.json", "engines/ui-hub/promote.py",
                     "engines/library/license_split_scan.mjs", "engines/library/tests/test_license_split_scan.mjs"):
            with self.subTest(path=path):
                plan = ci_plan.plan_ci("pull_request", changed_paths=[path])
                self.assertEqual(plan["mode"], "path-aware")
                self.assertTrue(plan["library"])
                self.assertTrue(plan["ui-hub"])
                for gate in ("people-graph", "declassified", "atlas-check", "books"):
                    self.assertFalse(plan[gate], gate)

    def test_library_shelf_steps_are_scoped(self):
        cases = (
            ("catalogs/declassified/collections.json", "declassified"),
            ("engines/declassified/verify_module.py", "declassified"),
            ("engines/atlas-check/doctor.py", "atlas-check"),
            ("catalogs/books/manifest.json", "books"),
            ("engines/books/tests/test_books.py", "books"),
        )
        for path, expected in cases:
            with self.subTest(path=path):
                plan = ci_plan.plan_ci("pull_request", changed_paths=[path])
                self.assertTrue(plan["library"])
                self.assertTrue(plan[expected])
                for gate in ci_plan.ALL_GATES:
                    if gate not in ("library", expected):
                        self.assertFalse(plan[gate], gate)

    def test_global_and_unknown_paths_fail_closed_to_full_run(self):
        for path in (
            ".github/workflows/ci.yml",
            "engines/library/ci_plan.py",
            "schemas/licence-allowlist.json",
            "some-unknown-dir/file.txt",
        ):
            with self.subTest(path=path):
                plan = ci_plan.plan_ci("pull_request", changed_paths=[path])
                self.assertEqual(plan["mode"], "full")
                self.assertTrue(all(plan[g] for g in ci_plan.ALL_GATES))

    def test_empty_changed_paths_fail_closed(self):
        plan = ci_plan.plan_ci("pull_request", changed_paths=[])
        self.assertEqual(plan["mode"], "full")
        self.assertTrue(all(plan[g] for g in ci_plan.ALL_GATES))


class EventsAndReuse(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_schedule_workflow_dispatch_and_unknown_events_always_run_full(self):
        for event in ("schedule", "workflow_dispatch", "merge_group", ""):
            with self.subTest(event=event):
                plan = ci_plan.plan_ci(
                    event,
                    root=self.root,
                    ref="refs/heads/main",
                    head_sha=SHA_A,
                    repo=REPO,
                    runs_data={"workflow_runs": [make_run()]},
                    jobs_data=make_jobs(),
                )
                self.assertEqual(plan["mode"], "full")
                self.assertFalse(plan["reused"])
                self.assertTrue(all(plan[g] for g in ci_plan.ALL_GATES))

    def test_main_push_without_pr_run_runs_full(self):
        plan = ci_plan.plan_ci("push", root=self.root, ref="refs/heads/main", head_sha=SHA_A, repo=REPO)
        self.assertEqual(plan["mode"], "full")
        self.assertFalse(plan["reused"])
        self.assertTrue(all(plan[g] for g in ci_plan.ALL_GATES))

    def test_exact_sha_verified_pr_run_is_reused_on_main_push(self):
        base, head = init_git_repo(
            self.root,
            [
                {"README.md": "v1\n", "engines/ui-hub/a.ts": "export const a = 1;\n"},
                {"engines/ui-hub/a.ts": "export const a = 2;\n"},
            ],
        )
        plan = ci_plan.plan_ci(
            "push",
            root=self.root,
            ref="refs/heads/main",
            base_sha=base,
            head_sha=head,
            repo=REPO,
            runs_data={"workflow_runs": [make_run(run_id=555, head_sha=head)]},
            jobs_data=make_jobs(people_graph="skipped", ui_hub="success"),
        )
        self.assertEqual(plan["mode"], "reuse")
        self.assertTrue(plan["reused"])
        self.assertEqual(plan["reused_run_id"], "555")
        self.assertTrue(all(not plan[g] for g in ci_plan.ALL_GATES))

    def test_sha_mismatch_fails_closed(self):
        base, head = init_git_repo(
            self.root,
            [
                {"README.md": "v1\n"},
                {"README.md": "v2\n"},
            ],
        )
        for bad_sha in (SHA_B, head.upper(), head[:12], "", ci_plan.ZERO_SHA):
            with self.subTest(bad_sha=bad_sha):
                plan = ci_plan.plan_ci(
                    "push",
                    root=self.root,
                    ref="refs/heads/main",
                    base_sha=base,
                    head_sha=head,
                    repo=REPO,
                    runs_data={"workflow_runs": [make_run(head_sha=bad_sha)]},
                    jobs_data=make_jobs(),
                )
                self.assertEqual(plan["mode"], "full")
                self.assertFalse(plan["reused"])
                self.assertTrue(all(plan[g] for g in ci_plan.ALL_GATES))

    def test_skipped_job_required_by_diff_fails_closed(self):
        base, head = init_git_repo(
            self.root,
            [
                {"engines/people-graph/a.py": "v1\n"},
                {"engines/people-graph/a.py": "v2\n"},
            ],
        )
        plan = ci_plan.plan_ci(
            "push",
            root=self.root,
            ref="refs/heads/main",
            base_sha=base,
            head_sha=head,
            repo=REPO,
            runs_data={"workflow_runs": [make_run(head_sha=head)]},
            jobs_data=make_jobs(people_graph="skipped", ui_hub="success"),
        )
        self.assertEqual(plan["mode"], "full")
        self.assertFalse(plan["reused"])

    def test_workflow_or_planner_edit_refuses_reuse(self):
        base, head = init_git_repo(
            self.root,
            [
                {".github/workflows/ci.yml": "name: ci\n"},
                {".github/workflows/ci.yml": "name: ci2\n"},
            ],
        )
        plan = ci_plan.plan_ci(
            "push",
            root=self.root,
            ref="refs/heads/main",
            base_sha=base,
            head_sha=head,
            repo=REPO,
            runs_data={"workflow_runs": [make_run(head_sha=head)]},
            jobs_data=make_jobs(),
        )
        self.assertEqual(plan["mode"], "full")
        self.assertFalse(plan["reused"])

    def test_newest_failed_run_blocks_older_green_run(self):
        runs = {
            "workflow_runs": [
                make_run(run_id=10, run_number=10, conclusion="success", head_sha=SHA_A),
                make_run(run_id=11, run_number=11, conclusion="failure", head_sha=SHA_A),
            ]
        }
        run, reason = ci_plan.pick_verified_pr_run(runs, SHA_A, REPO)
        self.assertIsNone(run)
        self.assertIn("failure", reason)

    def test_fork_repo_wrong_workflow_or_failed_library_fail_closed(self):
        base, head = init_git_repo(self.root, [{"README.md": "1\n"}, {"README.md": "2\n"}])
        cases = (
            (make_run(head_sha=head, head_repo="attacker/great-library"), make_jobs()),
            (make_run(head_sha=head, path=".github/workflows/other.yml"), make_jobs()),
            (make_run(head_sha=head, event="push"), make_jobs()),
            (make_run(head_sha=head), make_jobs(library="skipped")),
            (make_run(head_sha=head), make_jobs(ui_hub="cancelled")),
            (make_run(head_sha=head), {"jobs": []}),
        )
        for run_obj, jobs_obj in cases:
            with self.subTest(run_obj=run_obj, jobs_obj=jobs_obj):
                plan = ci_plan.plan_ci(
                    "push",
                    root=self.root,
                    ref="refs/heads/main",
                    base_sha=base,
                    head_sha=head,
                    repo=REPO,
                    runs_data={"workflow_runs": [run_obj]},
                    jobs_data=jobs_obj,
                )
                self.assertFalse(plan["reused"])
                self.assertEqual(plan["mode"], "full")

    def test_rename_out_of_shelf_still_runs_that_shelf(self):
        base, head = init_git_repo(
            self.root,
            [
                {"engines/ui-hub/old.ts": "export const x = 1;\n" * 10},
                {"engines/ui-hub/old.ts": None, "docs/old.md": "export const x = 1;\n" * 10},
            ],
        )
        plan = ci_plan.plan_ci("pull_request", root=self.root, base_sha=base, head_sha=head)
        self.assertTrue(plan["ui-hub"])
        self.assertFalse(plan["people-graph"])

    def test_invalid_diff_shas_fail_closed_on_pull_request(self):
        plan = ci_plan.plan_ci("pull_request", root=self.root, base_sha="not-a-sha", head_sha=SHA_A)
        self.assertEqual(plan["mode"], "full")
        self.assertTrue(all(plan[g] for g in ci_plan.ALL_GATES))

    def test_missing_diff_still_allows_reuse_only_when_all_jobs_succeeded(self):
        plan_ok = ci_plan.plan_ci(
            "push",
            root=self.root,
            ref="refs/heads/main",
            base_sha=ci_plan.ZERO_SHA,
            head_sha=SHA_A,
            repo=REPO,
            runs_data={"workflow_runs": [make_run(head_sha=SHA_A)]},
            jobs_data=make_jobs(library="success", people_graph="success", ui_hub="success"),
        )
        self.assertTrue(plan_ok["reused"])

        plan_fail = ci_plan.plan_ci(
            "push",
            root=self.root,
            ref="refs/heads/main",
            base_sha=ci_plan.ZERO_SHA,
            head_sha=SHA_A,
            repo=REPO,
            runs_data={"workflow_runs": [make_run(head_sha=SHA_A)]},
            jobs_data=make_jobs(library="success", people_graph="skipped", ui_hub="success"),
        )
        self.assertFalse(plan_fail["reused"])
        self.assertEqual(plan_fail["mode"], "full")

    def test_cli_outputs_and_pick_candidate(self):
        runs_path = self.root / "runs.json"
        jobs_path = self.root / "jobs.json"
        out_path = self.root / "gh_output.txt"
        runs_path.write_text(json.dumps({"workflow_runs": [make_run(run_id=777, head_sha=SHA_A)]}), encoding="utf-8")
        jobs_path.write_text(json.dumps(make_jobs()), encoding="utf-8")

        pick = subprocess.run(
            [sys.executable, "-B", "engines/library/ci_plan.py", "--pick-candidate", str(runs_path), "--sha", SHA_A, "--repo", REPO],
            cwd=ci_plan.ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(pick.stdout.strip(), "777")

        miss = subprocess.run(
            [sys.executable, "-B", "engines/library/ci_plan.py", "--pick-candidate", str(runs_path), "--sha", SHA_B, "--repo", REPO],
            cwd=ci_plan.ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(miss.stdout.strip(), "")

        subprocess.run(
            [
                sys.executable,
                "-B",
                "engines/library/ci_plan.py",
                "--event",
                "schedule",
                "--github-output",
                str(out_path),
            ],
            cwd=ci_plan.ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        output = dict(line.split("=", 1) for line in out_path.read_text(encoding="utf-8").splitlines())
        self.assertEqual(output["mode"], "full")
        self.assertEqual(output["reused"], "false")
        self.assertEqual(output["run_library"], "true")
        self.assertEqual(output["run_people_graph"], "true")
        self.assertEqual(output["run_ui_hub"], "true")


if __name__ == "__main__":
    unittest.main()
