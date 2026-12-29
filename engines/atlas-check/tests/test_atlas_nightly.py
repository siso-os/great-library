"""Offline regression tests for Atlas collectors, staging, input stamping, locking, disk guards, and rebuilds.

Runs anywhere with TZ=UTC and zero skips:
  python3 -m unittest discover -s engines/atlas-check/tests
"""
from __future__ import annotations

import collections
import fcntl
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

import atoms  # noqa: E402
import doctor  # noqa: E402
import rebuild  # noqa: E402


def just_written(path, at=None):
    """Put a young mtime on a file so young() is guaranteed True regardless of host speed."""
    ts = (time.time_ns() + 3600 * 10**9) if at is None else at
    os.utime(path, ns=(ts, ts))


def limit_counts_from(path):
    """A step's timeout begins once `path` exists so Python startup jitter does not flake the test."""
    real = subprocess.Popen.communicate

    def communicate(p, *args, **kw):
        end = time.monotonic() + 90
        while not path.exists() and p.poll() is None and time.monotonic() < end:
            time.sleep(0.02)
        return real(p, *args, **kw)

    return mock.patch.object(subprocess.Popen, "communicate", communicate)


class Scratch(unittest.TestCase):
    """Isolated temp Atlas home so rebuild tests never touch the host filesystem."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.home = self.d / "atlas"
        (self.home / "atoms").mkdir(parents=True)
        self.saved = {
            k: getattr(rebuild, k)
            for k in (
                "HOME", "LIVE", "NEXT", "FAILED", "LOG", "LOCK", "STATUS",
                "INPUTS", "HERE", "GRACE", "POLL", "REPO", "KNOW", "POST_HOOK_CMD",
            )
        }
        for k in ("LIVE", "NEXT", "FAILED", "LOCK", "STATUS", "INPUTS"):
            setattr(rebuild, k, self.home / getattr(rebuild, k).name)
        rebuild.HOME, rebuild.LOG, rebuild.GRACE, rebuild.POLL = self.home, self.home / "logs", 1.0, 0.1
        rebuild.REPO, rebuild.KNOW = self.d / "repo", self.d / "knowledge"
        rebuild.POST_HOOK_CMD = ""
        (rebuild.REPO / "library").mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"ATLAS_HOME": str(self.home)})
        self.env.start()
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
                p.wait()
        self.env.stop()
        for k, v in self.saved.items():
            setattr(rebuild, k, v)

    def rows(self):
        return [json.loads(line) for line in rebuild.STATUS.read_text(encoding="utf-8").splitlines()] if rebuild.STATUS.exists() else []

    def logged(self):
        return (rebuild.LOG / "rebuild.log").read_text(encoding="utf-8")

    def script(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"import sys\nsys.path.insert(0, {str(ENGINE)!r})\n" + body, encoding="utf-8")
        return path


class Timeouts(Scratch):
    def setUp(self):
        super().setUp()
        rebuild.HERE = self.d / "steps"
        c = rebuild.HERE / "collect"
        self.script(c / "quick.py", "print('quick: done')\n")
        self.script(c / "after.py", "print('after: done')\n")
        self.script(c / "sleepy.py", "import time\nprint('sleepy: started', flush=True)\ntime.sleep(60)\n")
        self.script(
            c / "stubborn.py",
            "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "print('stubborn: started', flush=True)\ntime.sleep(60)\n",
        )
        self.script(
            c / "writer.py",
            "import time\nfrom atoms import Writer, ent\n"
            "with Writer('writer', reset=True) as w:\n"
            "    w.add(ent('person', 'A'), 'kind_of', ent('topic', 'person:x'), 'test')\n"
            "    w.f.flush()\n    time.sleep(60)\n",
        )

    def test_a_collector_past_its_limit_is_killed_and_the_run_goes_on(self):
        old = self.home / "atoms" / "writer.jsonl"
        old.write_text("yesterday\n", encoding="utf-8")
        lim = {**rebuild.TIMEOUTS, "default": 60, "sleepy": 0.5, "writer": 0.2, "stubborn": 0.5}
        t = time.monotonic()
        failed = rebuild.collect(["quick", "sleepy"], lim, time.monotonic() + 600)
        with limit_counts_from(self.home / "atoms" / "writer.jsonl.partial"):
            failed += rebuild.collect(["writer"], lim, time.monotonic() + 600)
        failed += rebuild.collect(["stubborn", "after"], lim, time.monotonic() + 600)
        self.assertLess(time.monotonic() - t, 55)
        self.assertEqual([f.split(" ")[0] for f in failed], ["sleepy", "writer", "stubborn"])
        self.assertTrue(all("timed out after" in f for f in failed), failed)
        log = self.logged()
        self.assertRegex(log, r"collect sleepy: TIMED OUT after \d+s \(limit 0s\), killed; its last atoms stay")
        self.assertIn("collect after: exit 0", log, "the run goes on after a timeout")
        self.assertEqual(old.read_text(encoding="utf-8"), "yesterday\n", "a killed collector leaves its last atoms")
        self.assertTrue((self.home / "atoms" / "writer.jsonl.partial").exists())
        rows = self.rows()
        self.assertEqual([r["collector"] for r in rows], ["sleepy", "writer", "stubborn"])
        self.assertTrue(all(r["ok"] is False and "timed out" in r["note"] for r in rows))

    def test_staged_copies_go_even_when_a_collector_is_killed(self):
        self.script(
            rebuild.HERE / "collect" / "stager.py",
            "import time\nfrom atoms import STAGE\n"
            "print('stager: crashed run', 'gone' if not (STAGE / 'old').exists() else 'left', flush=True)\n"
            "(STAGE / 'x').mkdir(parents=True)\n(STAGE / 'x' / 'copy.sqlite').write_bytes(b'0' * 10)\n"
            "time.sleep(60)\n",
        )
        (self.home / "stage" / "old").mkdir(parents=True)
        with limit_counts_from(self.home / "stage" / "x" / "copy.sqlite"):
            failed = rebuild.collect(["stager"], {**rebuild.TIMEOUTS, "stager": 0.2}, time.monotonic() + 600)
        self.assertEqual([f.split(" ")[0] for f in failed], ["stager"])
        self.assertIn("stager: crashed run gone", self.logged())
        self.assertFalse((self.home / "stage").exists(), "the killed collector's copy is gone")

    def test_the_collect_budget_skips_what_is_left(self):
        failed = rebuild.collect(["quick", "after"], rebuild.TIMEOUTS, time.monotonic() - 1)
        self.assertEqual(failed, ["quick (skipped: collect budget spent)", "after (skipped: collect budget spent)"])

    def test_a_step_that_will_not_die_is_left_behind(self):
        with mock.patch("os.killpg"), warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)
            t = time.monotonic()
            code, _, _, _ = rebuild.step("collect sleepy", [sys.executable, str(rebuild.HERE / "collect/sleepy.py")], 0.3)
        self.assertIsNone(code)
        self.assertLess(time.monotonic() - t, 30)
        pid = int(re.search(r"pid (\d+) still alive", self.logged()).group(1))
        try:
            os.kill(pid, signal.SIGKILL)
        finally:
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                pass

    def test_limits_from_env_and_flags(self):
        with mock.patch.dict(os.environ, {"ATLAS_TIMEOUTS": "repo_cards=60, build=7"}):
            lim = rebuild.limits(["build=8,doctor=9", "wait=1.5"])
        self.assertEqual((lim["repo_cards"], lim["build"], lim["doctor"], lim["wait"]), (60, 8, 9, 1.5))
        self.assertEqual(lim["people_v2"], rebuild.TIMEOUTS["people_v2"])
        with self.assertRaises(SystemExit):
            rebuild.limits(["build"])


class Rebuild(Scratch):
    """rebuild() end to end with stand-in steps: a timed-out collector, the build, the doctor's report, the swap."""

    METRICS = {
        k: 1
        for k in (
            "claims_in_index", "claims_in_library", "named_speaker_one_person", "named_speaker_claims",
            "unnamed_speaker_claims", "credited_speaker_claims", "about_resolved", "about_mentions",
            "about_strings_resolved", "about_strings", "products", "products_with_maker",
            "book_authors", "books_with_author", "books", "book_authors_one_record",
            "book_authors_with_wikidata", "book_author_edges_doubled", "youtube_dated",
            "youtube_works", "repo_cards", "people", "rated_people", "foundry_tiered_people",
            "speakers_with_namesakes",
        )
    }

    def setUp(self):
        super().setUp()
        rebuild.HERE = self.d / "steps"
        self.script(rebuild.HERE / "collect/sleepy.py", "import time\ntime.sleep(60)\n")
        self.script(rebuild.HERE / "collect/quick.py", "print('quick: done')\n")
        self.build(hang=False)
        self.doctor(hang=False)
        rebuild.LIVE.write_text("yesterday's index", encoding="utf-8")
        self.room = mock.patch.object(rebuild, "room", lambda: (True, 96.0, 9.0))
        self.room.start()

    def tearDown(self):
        self.room.stop()
        super().tearDown()

    def build(self, hang):
        self.script(
            rebuild.HERE / "build.py",
            ("import time\ntime.sleep(60)\n" if hang else "")
            + "out = sys.argv[sys.argv.index('--out') + 1]\nopen(out, 'w').write('new index')\nprint('done')\n",
        )

    def doctor(self, hang):
        report = {
            "ok": True,
            "metrics": {**self.METRICS, "built_at": "now", "books": 80000},
            "floors": {"books": 79071},
            "failed": [],
        }
        self.script(
            rebuild.HERE / "doctor.py",
            ("import time\ntime.sleep(60)\n" if hang else "")
            + f"print('noise {{')\nprint({json.dumps(json.dumps(report, indent=1))})\n",
        )

    def test_pass_swaps_in_and_names_the_timed_out_collector(self):
        lim = {**rebuild.TIMEOUTS, "sleepy": 0.5}
        self.assertEqual(rebuild.rebuild(("quick", "sleepy"), lim=lim), 0)
        self.assertEqual(rebuild.LIVE.read_text(encoding="utf-8"), "new index")
        last = self.rows()[-1]
        self.assertTrue(last["ok"])
        self.assertRegex(last["note"], r"^collectors failed: sleepy \(timed out after \d+s\)$")
        self.assertIn("doctor: PASS", self.logged())
        self.assertEqual(rebuild.LOCK.read_text(encoding="utf-8"), "", "the lock record is cleared on exit")

    def test_a_clock_set_back_does_not_change_what_a_step_took(self):
        real, asked = time.time, []

        def back():
            asked.append(1)
            return real() - 5 * len(asked)

        self.build(hang=True)
        with mock.patch.object(rebuild.time, "time", back):
            self.assertEqual(rebuild.rebuild(("quick", "sleepy"), lim={**rebuild.TIMEOUTS, "sleepy": 0.5, "build": 0.5}), 1)
        self.assertGreater(len(asked), 1, "the lock record still records wall time")
        self.assertRegex(self.logged(), r"collect sleepy: TIMED OUT after \d+s")
        self.assertRegex(self.rows()[-1]["note"], r"^build timed out after \d+s$")

    def test_a_build_past_its_limit_leaves_the_index(self):
        self.build(hang=True)
        self.assertEqual(rebuild.rebuild(("quick",), lim={**rebuild.TIMEOUTS, "build": 0.5}), 1)
        self.assertEqual(rebuild.LIVE.read_text(encoding="utf-8"), "yesterday's index")
        self.assertFalse(rebuild.NEXT.exists())
        self.assertRegex(self.rows()[-1]["note"], r"^build timed out after \d+s$")

    def test_a_doctor_past_its_limit_leaves_the_index(self):
        self.doctor(hang=True)
        self.assertEqual(rebuild.rebuild(("quick",), lim={**rebuild.TIMEOUTS, "doctor": 0.5}), 1)
        self.assertEqual(rebuild.LIVE.read_text(encoding="utf-8"), "yesterday's index")
        self.assertEqual(rebuild.FAILED.read_text(encoding="utf-8"), "new index")
        self.assertRegex(self.rows()[-1]["note"], r"^doctor timed out after \d+s$")


class PostHook(Scratch):
    def nightly(self, script, *flags):
        said = []
        with mock.patch.object(rebuild, "rebuild", lambda *a, **k: said.append("rebuild") or 0), \
             mock.patch.object(rebuild, "log", said.append), mock.patch.object(rebuild, "POST_HOOK_CMD", script):
            return rebuild.main(list(flags)), said

    def test_nightly_runs_configured_post_hook(self):
        code, said = self.nightly("echo data map: nothing new", "--nightly")
        self.assertEqual((code, said[0]), (0, "rebuild"))
        self.assertRegex(said[1], r"^post-hook: ok in \d+s  data map: nothing new$")

    def test_a_failing_post_hook_does_not_fail_the_rebuild(self):
        code, said = self.nightly("echo no key >&2; exit 4", "--nightly")
        self.assertEqual(code, 0)
        self.assertRegex(said[1], r"^post-hook: FAILED \(exit 4\) in \d+s  no key$")

    def test_manual_rebuild_and_empty_post_hook_do_not_invoke_hook(self):
        self.assertEqual(self.nightly("echo no", "--collect", "none")[1], ["rebuild"])
        self.assertEqual(self.nightly("", "--nightly")[1], ["rebuild"])


class InputGate(Rebuild):
    """Input gate: unchanged inputs skip the build (enforce) or log 'would skip' (dry-run)."""

    def setUp(self):
        super().setUp()
        self.builds = self.d / "builds"
        self.script(
            rebuild.HERE / "build.py",
            f"open({str(self.builds)!r}, 'a').write('x')\n"
            "out = sys.argv[sys.argv.index('--out') + 1]\nopen(out, 'w').write('new index')\nprint('done')\n",
        )
        (self.home / "atoms" / "people.jsonl").write_text('{"atom": 1}\n', encoding="utf-8")
        (rebuild.REPO / "library" / "claims.jsonl").write_text("claim\n", encoding="utf-8")
        (rebuild.REPO / "atlas").mkdir()
        (rebuild.REPO / "atlas" / "STATUS.md").write_text("not an input\n", encoding="utf-8")
        tj = rebuild.KNOW / "youtube" / "someone" / "2026-12-01_abc" / "transcript.json"
        tj.parent.mkdir(parents=True)
        tj.write_text("[]", encoding="utf-8")
        self.env_gate = mock.patch.dict(os.environ, {"ATLAS_INPUT_GATE": ""})
        self.env_gate.start()

    def tearDown(self):
        self.env_gate.stop()
        super().tearDown()

    def run_once(self, mode=None):
        return rebuild.rebuild(("quick",), lim=rebuild.TIMEOUTS, mode=mode)

    def count(self):
        return len(self.builds.read_text(encoding="utf-8")) if self.builds.exists() else 0

    def test_missing_builder_fails_before_launch_and_keeps_live_index(self):
        builder = rebuild.HERE / "build.py"
        builder.unlink()
        with mock.patch.dict(os.environ, {"ATLAS_BUILDER": ""}), mock.patch.object(rebuild, "step") as step:
            self.assertEqual(rebuild.main(["--collect", "none"]), 1)
            step.assert_not_called()
        note = f"missing builder script: {builder} (pass --builder or set ATLAS_BUILDER)"
        self.assertIn(note, self.logged())
        self.assertFalse(self.rows()[-1]["ok"])
        self.assertEqual(self.rows()[-1]["note"], note)
        self.assertEqual(rebuild.LIVE.read_text(encoding="utf-8"), "yesterday's index")
        self.assertFalse(rebuild.INPUTS.exists())
        self.assertEqual(rebuild.LOCK.read_text(encoding="utf-8"), "")

    def test_builder_flag_overrides_env_even_when_data_is_unchanged(self):
        def builder(name):
            return self.script(
                self.d / f"{name} builder.py",
                f"open(sys.argv[sys.argv.index('--out') + 1], 'w').write({name!r})\n",
            )

        args = ["--collect", "none", "--input-gate", "enforce"]
        with mock.patch.dict(os.environ, {"ATLAS_BUILDER": str(builder("env"))}):
            self.assertEqual(rebuild.main(args), 0)
            self.assertEqual(rebuild.LIVE.read_text(encoding="utf-8"), "env")
            self.assertEqual(rebuild.main([*args, "--builder", os.path.relpath(builder("flag"))]), 0)
            self.assertEqual(rebuild.LIVE.read_text(encoding="utf-8"), "flag")
            self.assertEqual(self.count(), 0)

    def test_the_fingerprint_names_every_input_and_not_status(self):
        names = [n for n, _ in rebuild.input_files()]
        self.assertEqual(
            names,
            [
                "atoms/people.jsonl",
                "know/youtube/someone/2026-12-01_abc/transcript.json",
                "repo/library/claims.jsonl",
            ],
        )

    def test_dry_run_logs_would_skip_and_still_builds(self):
        self.assertEqual(self.run_once(), 0)
        self.assertIn("no fingerprint of the live index yet; building", self.logged())
        self.assertTrue(rebuild.INPUTS.exists(), "the fingerprint is saved beside the index at the swap")
        self.assertEqual(self.run_once(), 0)
        self.assertEqual(self.count(), 2, "dry run builds anyway")
        self.assertRegex(
            self.logged(),
            r"inputs unchanged since the build of \S+ \(digest [0-9a-f]{12}, 3 files, "
            r"[\d.]+s\): would skip the build \(dry run, building anyway",
        )

    def test_an_input_rewritten_within_one_tick_is_built_again(self):
        f = self.home / "atoms" / "people.jsonl"
        just_written(f)
        self.assertEqual(self.run_once("enforce"), 0)
        f.write_text('{"atom": 2}\n', encoding="utf-8")
        just_written(f)
        self.assertEqual(self.run_once("enforce"), 0)
        self.assertEqual(self.count(), 2, "the build saw the change")

    def test_enforce_skips_an_unchanged_night(self):
        self.assertEqual(self.run_once("enforce"), 0)
        rows = len(self.rows())
        with mock.patch.dict(os.environ, {"ATLAS_INPUT_GATE": "enforce"}):
            self.assertEqual(self.run_once(), 0)
        self.assertEqual(self.count(), 1, "the second run did not build")
        self.assertIn("inputs unchanged", self.logged())
        self.assertIn("skipped the build; atlas.sqlite kept as it is", self.logged())
        last = self.rows()[rows:]
        self.assertEqual(
            [(r["ok"], r.get("skipped"), r["note"]) for r in last],
            [(True, True, "inputs unchanged: build skipped")],
        )

    def test_any_changed_input_builds(self):
        self.run_once("enforce")
        for change, name in [
            (lambda: (self.home / "atoms" / "people.jsonl").write_text('{"atom": 2}\n', encoding="utf-8"), "atoms/people.jsonl"),
            (lambda: (rebuild.REPO / "library" / "new.jsonl").write_text("c\n", encoding="utf-8"), "repo/library/new.jsonl"),
            (lambda: next(rebuild.KNOW.rglob("transcript.json")).unlink(), "know/youtube/someone/2026-12-01_abc/transcript.json"),
        ]:
            n = self.count()
            change()
            self.assertEqual(self.run_once("enforce"), 0)
            self.assertEqual(self.count(), n + 1, name)
            self.assertIn("input gate: 1 inputs changed since", self.logged())
            self.assertIn(f"({name}); building", self.logged())
        (rebuild.REPO / "atlas" / "STATUS.md").write_text("tonight's row\n", encoding="utf-8")
        self.run_once("enforce")
        self.assertEqual(self.count(), 4, "STATUS.md is not an input")

    def test_a_changed_index_full_or_off_builds(self):
        self.run_once("enforce")
        st = rebuild.LIVE.stat()
        os.utime(rebuild.LIVE, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
        self.run_once("enforce")
        self.assertEqual(self.count(), 2)
        self.assertIn("the live index changed since its fingerprint", self.logged())
        with mock.patch.dict(os.environ, {"ATLAS_COLLECT_FULL": "1"}):
            self.run_once("enforce")
        self.run_once("off")
        self.assertEqual(self.count(), 4)
        self.assertIn("input gate bypassed (--full): building", self.logged())
        self.assertIn("input gate off: building", self.logged())

    def test_a_failed_doctor_saves_no_fingerprint(self):
        report = {"ok": False, "metrics": {**self.METRICS, "books": 1}, "floors": {"books": 79071}, "failed": []}
        self.script(rebuild.HERE / "doctor.py", f"print({json.dumps(json.dumps(report))})\n")
        self.assertEqual(self.run_once("enforce"), 1)
        self.assertFalse(rebuild.INPUTS.exists())

    def test_an_unchanged_file_is_not_read_again(self):
        for _, f in rebuild.input_files():
            os.utime(f, (time.time() - 60,) * 2)
        self.run_once()
        with mock.patch.object(rebuild, "sha256_file", side_effect=AssertionError("read again")):
            fp = rebuild.fingerprint(rebuild.saved_inputs())
        self.assertEqual(fp["digest"], rebuild.saved_inputs()["digest"])

    def test_a_bad_mode_is_refused(self):
        with self.assertRaises(SystemExit):
            rebuild.gate_mode("maybe")
        self.assertEqual(rebuild.gate_mode(None), "dry-run", "dry run is the default")


class Room(Scratch):
    """Free-space precheck: index size x 1.2 plus host floor, before collect and again before build."""

    def setUp(self):
        super().setUp()
        rebuild.LIVE.write_bytes(b"0" * 1000)
        self.free = None
        usage = lambda _p: shutil._ntuple_diskusage(10**12, 0, self.free)
        self.patch = mock.patch.object(rebuild.shutil, "disk_usage", usage)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def test_the_need_is_the_index_x_1_2_plus_the_host_floor(self):
        with mock.patch.object(rebuild, "LIVE", rebuild.LIVE), mock.patch.dict(os.environ, {"ATLAS_HOST_FLOOR_GB": "8"}):
            rebuild.LIVE.write_bytes(b"")
            os.truncate(rebuild.LIVE, 4_570_000_000)
            self.free = int(13.4e9)
            ok, _free, need = rebuild.room()
            self.assertFalse(ok)
            self.assertAlmostEqual(need, 4.57 * 1.2 + 8, places=3)
            self.free = int(13.5e9)
            self.assertTrue(rebuild.room()[0])

    def test_short_of_room_it_refuses_to_start_exit_2(self):
        self.free = int(7.9e9)
        with mock.patch.object(rebuild, "collect", side_effect=AssertionError("collected")):
            self.assertEqual(rebuild.rebuild(("quick",), lim=rebuild.TIMEOUTS), 2)
        last = self.rows()[-1]
        self.assertTrue(last["refused"])
        self.assertRegex(
            last["note"],
            r"^refused to start: 7\.9 GB free, under the index size x 1\.2 plus the host "
            r"floor \(8\.0 GB\) = 8\.0 GB; previous index kept",
        )
        self.assertEqual(rebuild.LIVE.read_bytes(), b"0" * 1000)

    def test_room_is_checked_again_before_the_build(self):
        self.free = int(20e9)

        def eat(*_a):
            self.free = int(1e9)
            return []

        with mock.patch.object(rebuild, "collect", side_effect=eat), \
                mock.patch.object(rebuild, "step", side_effect=AssertionError("built")):
            self.assertEqual(rebuild.rebuild(("quick",), lim=rebuild.TIMEOUTS, mode="off"), 2)
        self.assertIn("refused to build: 1.0 GB free", self.logged())


class Lock(Scratch):
    def holder(self, span=-1.0, mode="rebuild"):
        body = {
            "rebuild": "f = rebuild.take_lock(rebuild.limits(), SPAN)\n",
            "stubborn": "signal.signal(signal.SIGTERM, signal.SIG_IGN)\nf = rebuild.take_lock(rebuild.limits(), SPAN)\n",
            "silent": "f = open(rebuild.LOCK, 'a')\nfcntl.flock(f, fcntl.LOCK_EX)\n",
        }[mode]
        path = self.script(
            self.d / f"holder_{mode}.py",
            f"import fcntl, signal, time\nimport rebuild\nSPAN = {span}\n{body}print('locked', flush=True)\ntime.sleep(120)\n",
        )
        p = subprocess.Popen([sys.executable, str(path)], stdout=subprocess.PIPE, text=True)
        self.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), "locked")
        return p

    def wait_dead(self, p, secs=10):
        try:
            p.wait(timeout=secs)
        except subprocess.TimeoutExpired:
            pass
        return p.poll() is not None

    def test_the_record_and_its_release(self):
        f = rebuild.take_lock(rebuild.TIMEOUTS, 100)
        rec = json.loads(rebuild.LOCK.read_text(encoding="utf-8"))
        self.assertEqual(rec["pid"], os.getpid())
        self.assertAlmostEqual(rec["until"], time.time() + 100, delta=10)
        self.assertLessEqual(rec["born"], rec["started"])
        rebuild.release(f)
        self.assertEqual(rebuild.LOCK.read_text(encoding="utf-8"), "")

    def test_a_stale_holder_is_stopped_and_the_lock_taken(self):
        p = self.holder()
        f = rebuild.take_lock(rebuild.TIMEOUTS, 100)
        self.assertIsNotNone(f)
        self.assertTrue(self.wait_dead(p))
        self.assertEqual(json.loads(rebuild.LOCK.read_text(encoding="utf-8"))["pid"], os.getpid())
        self.assertIn("ran past its limits", self.rows()[-1]["note"])
        rebuild.release(f)

    def test_a_stale_holder_ignoring_term_gets_kill(self):
        p = self.holder(mode="stubborn")
        f = rebuild.take_lock(rebuild.TIMEOUTS, 100)
        self.assertIsNotNone(f)
        self.assertTrue(self.wait_dead(p))
        self.assertEqual(p.returncode, -signal.SIGKILL)
        rebuild.release(f)

    def test_a_stale_holder_that_cannot_die_loses_its_lock_file(self):
        p = self.holder()
        with mock.patch("os.kill"):
            f = rebuild.take_lock(rebuild.TIMEOUTS, 100)
        self.assertIsNotNone(f)
        self.assertIsNone(p.poll(), "still alive, as a stuck process would be")
        self.assertTrue((self.home / f"rebuild.lock.stale-{p.pid}").exists())
        self.assertEqual(json.loads(rebuild.LOCK.read_text(encoding="utf-8"))["pid"], os.getpid())
        self.assertIn("set aside", self.logged())
        rebuild.release(f)

    def test_a_holder_within_its_time_is_waited_for_then_refused(self):
        p = self.holder(span=3600)
        t = time.monotonic()
        self.assertIsNone(rebuild.take_lock({**rebuild.TIMEOUTS, "wait": 0.5}, 100))
        self.assertLess(time.monotonic() - t, 30)
        self.assertIsNone(p.poll(), "a holder within its time is never stopped")
        last = self.rows()[-1]
        self.assertTrue(last["refused"])
        self.assertIn(f"rebuild pid {p.pid}", last["note"])

    def test_a_holder_that_does_not_say_is_never_stopped(self):
        p = self.holder(mode="silent")
        self.assertIsNone(rebuild.take_lock({**rebuild.TIMEOUTS, "wait": 0.5}, 100))
        self.assertIsNone(p.poll())
        self.assertIn("another process", self.rows()[-1]["note"])

    def test_a_reused_pid_is_not_the_holder(self):
        rebuild.LOCK.write_text(
            json.dumps({"pid": os.getpid(), "born": 0, "started": 0, "until": 0, "cmd": " ".join(sys.argv)}),
            encoding="utf-8",
        )
        with open(rebuild.LOCK, "a+", encoding="utf-8") as f:
            self.assertIsNone(rebuild.holder(f), "our pid, but not the process that wrote the record")


def identity_db(path, cards):
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.executescript(
        """CREATE TABLE repo_card (canonical_id TEXT PRIMARY KEY, full_name TEXT, stars INTEGER,
        language TEXT, pushed_at TEXT, created_at TEXT, description TEXT, topics_json TEXT NOT NULL, archived INTEGER,
        fork INTEGER); CREATE INDEX idx_repo_card_fullname ON repo_card(full_name); CREATE TABLE other (x);"""
    )
    c.executemany("INSERT INTO repo_card VALUES (?,?,?,?,?,?,?,?,?,?)", cards)
    c.commit()
    c.close()


def people_db(path, people, ids, content=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.executescript(
        """CREATE TABLE person (person_id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
        state TEXT NOT NULL, primary_tier TEXT, birth_year INTEGER);
        CREATE INDEX ix_person_state ON person(state);
        CREATE TABLE external_ids (person_id TEXT NOT NULL, platform TEXT NOT NULL, value TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 1.0, PRIMARY KEY (person_id, platform, value));
        CREATE INDEX ix_extid_lookup ON external_ids(platform, value);
        CREATE INDEX ix_extid_value_lower ON external_ids(platform, lower(value));
        CREATE TABLE person_content (person_id TEXT NOT NULL, domain TEXT NOT NULL, content_ref TEXT NOT NULL,
        role TEXT NOT NULL, title TEXT, observed_at TEXT, meta_json TEXT NOT NULL DEFAULT '{}',
        PRIMARY KEY (person_id, domain, content_ref, role));
        CREATE INDEX ix_pc_person ON person_content(person_id); CREATE TABLE other (x);"""
    )
    rows = [(*p, None) if len(p) == 5 else p for p in people]
    c.executemany("INSERT INTO person VALUES (?,?,?,?,?,?)", rows)
    c.executemany("INSERT INTO external_ids VALUES (?,?,?,?)", ids)
    c.executemany("INSERT INTO person_content VALUES (?,?,?,?,?,?,?)", content)
    c.commit()
    c.close()


CARDS = [
    ("c1", "Zeta/Repo", 5, "Go", "2024-01-02T00:00:00Z", "2020-05-06T00:00:00Z", "zeta", '["a", "b"]', 0, 0),
    ("c2", "alpha/repo", 10, "Python", None, "2019-01-01", "x" * 300, json.dumps([f"t{i}" for i in range(10)]), 1, 1),
    ("c3", None, 1, None, None, None, None, "[]", 0, 0),
    ("c4", "bad name/x", 1, None, None, None, None, "[]", 0, 0),
    ("c5", "acme/tool", 0, None, None, None, None, "not json", None, None),
    ("c6", "dup/thing", 3, "C", "2023-03-03", "2022-02-02", "", "[]", 0, 0),
    ("c7", "solo/x", 1, None, None, None, None, "[]", 0, 0),
    ("c8", "beta/one", 2, None, None, None, "b1", "[]", 0, 0),
    ("c9", "beta/Two", 2, None, None, None, "b2", "[]", 0, 0),
    ("c10", "Émile/x", 1, None, None, None, None, "[]", 0, 0),
    ("c11", "zed/z", 1, None, None, None, None, "[]", 0, 0),
]
PEOPLE = [
    ("gh:zed", "Zed Person", "human", "linked", "A"),
    ("gh:amy", "Amy", "human", "tracked", None),
    ("org:acme-corp", "Acme Corp", "organisation", "linked", None),
    ("gh:merged", "Old", "human", "merged", "S"),
    ("bk:jefferson, thomas|1743-1826", "Jefferson, Thomas", "human", "linked", None),
    ("gh:noids", "No Ids", "human", "linked", "B"),
]
IDS = [
    ("gh:zed", "github_login", "dup", 1.0),
    ("gh:amy", "github_login", "dup", 0.9),
    ("gh:zed", "github_login", "@Zed", 1.0),
    ("gh:zed", "x_handle", "@zedx", 1.0),
    ("gh:zed", "wikidata", "Q42", 1.0),
    ("gh:zed", "orcid", "0000-0002-1825-0097", 1.0),
    ("gh:amy", "youtube_channel_id", "UC" + "a" * 22, 1.0),
    ("gh:amy", "github_login", "bad login", 1.0),
    ("gh:merged", "github_login", "solo", 1.0),
    ("org:acme-corp", "github_login", "Acme", 0.8),
    ("gh:amy", "website", "https://amy.example", 1.0),
]
CONTENT = [
    ("gh:zed", "github", "Zeta/Repo", "owner", None, "2021-02-03", '{"created_at": "2020-01-01"}'),
    ("gh:zed", "github", "alpha/repo", "author", None, None, '{"created_at": "2019-06-01"}'),
    ("org:acme-corp", "github", "acme/tool", "author", None, None, '{"created_at": "2018-01-01"}'),
    ("bk:jefferson, thomas|1743-1826", "book", "1", "author", "Held By Books", None, "{}"),
    ("bk:jefferson, thomas|1743-1826", "book", "2", "author", "Declaration", None, "{}"),
    ("gh:amy", "youtube_channel", "UC" + "a" * 22, "host", "Amy TV", None, "{}"),
    ("gh:amy", "youtube_video", "abcdefghijk", "host", "A Talk", None, '{"published_at": "2023-04-05"}'),
    ("gh:amy", "youtube_video", "bcdefghijkl", "author", None, None, "{}"),
    ("gh:merged", "github", "solo/x", "owner", None, None, "{}"),
    ("gh:zed", "x_post", "123", "author", None, None, "{}"),
    ("orphan", "github", "o/r", "owner", None, None, "{}"),
]
ORGS = [
    {
        "s": {"type": "person", "name": "B", "ids": {"github": "b"}},
        "p": "member_of",
        "o": {"type": "org", "name": "Beta Org", "ids": {"github": "Beta"}},
        "src": "t",
        "by": "github_orgs",
        "conf": 1,
    }
]


class Staging(unittest.TestCase):
    """atoms.store reads a store from a sequential staged copy and removes it after."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.patch = mock.patch.object(atoms, "STAGE", self.d / "stage")
        self.patch.start()
        room = mock.patch.object(atoms, "STAGE_KEEP_FREE", 0)
        room.start()
        self.addCleanup(room.stop)
        self.db = self.d / "external" / "s.sqlite"
        self.db.parent.mkdir()
        c = sqlite3.connect(self.db)
        c.executescript("CREATE TABLE t (x); INSERT INTO t VALUES (1), (2);")
        c.close()

    def tearDown(self):
        self.patch.stop()

    def staged(self):
        return [p for p in (self.d / "stage").rglob("*") if p.is_file()]

    def test_a_store_is_read_in_place_when_the_disk_would_run_low(self):
        Free = collections.namedtuple("Free", "free")
        for free, copied in ((5.8e9, False), (6.5e9, True)):
            with mock.patch.object(atoms, "STAGE_KEEP_FREE", 6e9), mock.patch.object(
                atoms.shutil, "disk_usage", return_value=Free(free)
            ):
                self.assertEqual(atoms.stage(self.db)[0] is not None, copied, free)

    def test_a_store_is_read_from_a_copy_that_is_gone_after(self):
        with atoms.store(self.db) as (db, how):
            self.assertEqual(db.execute("SELECT count(*) FROM t").fetchone()[0], 2)
            self.assertRegex(how, r"^s\.sqlite staged 0\.00 GiB in \d+s$")
            [copy] = self.staged()
            self.assertEqual(copy.read_bytes(), self.db.read_bytes())
            self.assertEqual(Path(db.execute("PRAGMA database_list").fetchone()[2]).resolve(), copy.resolve())
        self.assertEqual(self.staged(), [])

    def test_read_in_place_when_off_short_of_room_mid_commit_or_changed(self):
        for why, patch in (
            ("staging off", mock.patch.dict(os.environ, {"ATLAS_STAGE": "off"})),
            ("too little to copy", mock.patch.object(atoms, "STAGE_KEEP_FREE", 1e18)),
        ):
            with patch, atoms.store(self.db) as (db, how):
                self.assertEqual(db.execute("SELECT count(*) FROM t").fetchone()[0], 2)
                self.assertTrue(how.startswith("s.sqlite read in place (") and why in how, how)
                self.assertEqual(self.staged(), [])
        real, seen = atoms.stamp, []

        def moving(path):
            st = real(path)
            if st and Path(path) == self.db.resolve():
                seen.append(path)
                st = [*st[:2], st[2] + len(seen)]
            return st

        with mock.patch.object(atoms, "stamp", moving):
            self.assertEqual(atoms.stage(self.db), (None, "it changed while it was copied"))
        self.assertEqual(self.staged(), [])
        self.db.with_name("s.sqlite-wal").write_bytes(b"\0" * 32)
        self.assertEqual(atoms.stage(self.db), (None, "commits wait in its -wal"))


class Collectors(unittest.TestCase):
    """End-to-end deterministic tests for repo_cards, people_v2, books, and graph_import collectors."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.domains = self.d / "domains"
        self.atlas_home = self.d / "atlas"
        self.cards = self.domains / "github/identity/identity.sqlite"
        self.people = self.domains / "people/people_v2.sqlite"
        self.books = self.domains / "books/books.sqlite"
        self.passages = self.domains / "books/passage_summary.sqlite"
        identity_db(self.cards, [CARDS[i] for i in (4, 0, 8, 2, 1, 10, 5, 3, 7, 9, 6)])
        people_db(self.people, PEOPLE, IDS, CONTENT)
        self.books.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.books) as b:
            b.executescript(
                """CREATE TABLE book (gid INTEGER PRIMARY KEY, title TEXT, authors TEXT, language TEXT, issued TEXT);
                CREATE TABLE book_subject (gid INTEGER, subject TEXT);
                CREATE TABLE book_external (ext_id TEXT PRIMARY KEY, title TEXT, year TEXT, language TEXT);
                INSERT INTO book VALUES (1, 'Notes on State', 'Jefferson, Thomas, 1743-1826', 'en', '1991-01-01');
                INSERT INTO book VALUES (3, 'Happy Thoughts', 'Burnand, F. C. (Francis Cowley), 1836-1917 [Editor]; Various', 'en', '2001-05-01');
                INSERT INTO book_subject VALUES (1, 'History'), (1, 'Politics');
                INSERT INTO book_external VALUES ('ia-demo-1', 'External Archive Volume', '1920', 'en');"""
            )
        with sqlite3.connect(self.passages) as ps:
            ps.executescript(
                "CREATE TABLE book_passages (gid INTEGER, passage_count INTEGER, word_count INTEGER);"
                "INSERT INTO book_passages VALUES (1, 12, 4200);"
            )
        (self.atlas_home / "atoms").mkdir(parents=True)
        (self.atlas_home / "atoms/github_orgs.jsonl").write_text(
            "".join(json.dumps(a) + "\n" for a in ORGS), encoding="utf-8"
        )

    def run_collector(self, name, *args, extra_env=None):
        script = ENGINE / "collect" / f"{name}.py"
        env = {
            **os.environ,
            "ATLAS_HOME": str(self.atlas_home),
            "ATLAS_DOMAINS_DIR": str(self.domains),
            "ATLAS_STAGE_KEEP_FREE": "0",
            "ATLAS_OFFLINE": "1",
        }
        for key in ("ATLAS_COLLECT_FULL", "ATLAS_BOOKS_DB", "ATLAS_PEOPLE_DB", "ATLAS_CARDS_DB", "ATLAS_PASSAGES_DB"):
            env.pop(key, None)
        if extra_env:
            env.update(extra_env)
        r = subprocess.run([sys.executable, str(script), *args], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([p for p in (self.atlas_home / "stage").rglob("*") if p.is_file()], [], "staged copy left behind")
        return r.stdout.strip().splitlines()[-1]

    def load_atoms(self, name):
        path = self.atlas_home / "atoms" / f"{name}.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def test_repo_cards_emits_deterministic_atoms_and_diffs_incrementally(self):
        line = self.run_collector("repo_cards")
        self.assertIn("no last file", line)
        self.assertRegex(line, r"\(people_v2\.sqlite staged [0-9.]+ GiB in \d+s; identity\.sqlite staged ")
        recs = self.load_atoms("repo_cards")
        repo_names = [a["s"]["name"] for a in recs if a["p"] == "kind_of"]
        self.assertEqual(
            repo_names,
            ["Zeta/Repo", "acme/tool", "alpha/repo", "beta/Two", "beta/one", "dup/thing", "solo/x", "zed/z"],
            "invalid/non-ASCII/null full_names filtered and remaining sorted in full_name order",
        )
        owners = {a["s"]["name"]: a["o"]["ids"] for a in recs if a["p"] == "owned_by"}
        self.assertEqual(
            sorted(owners),
            ["acme/tool", "beta/Two", "beta/one", "dup/thing", "zed/z"],
            "Zeta/Repo owner unknown; merged person owns nothing (solo/x)",
        )
        self.assertEqual(owners["dup/thing"], {"people_v2": "gh:zed", "github": "dup"})
        self.assertEqual(owners["zed/z"], {"people_v2": "gh:zed", "github": "zed"}, "'@Zed' normalizes to zed")
        self.assertEqual(owners["beta/one"], {"github": "beta"}, "owner joined from github_orgs atoms")
        alpha = next(a for a in recs if a["s"]["name"] == "alpha/repo" and a["p"] == "kind_of")
        self.assertEqual(len(alpha["x"]["description"]), 200)
        self.assertEqual(len(alpha["x"]["topics"]), 8)
        self.assertTrue(alpha["x"]["archived"])
        self.assertTrue(alpha["x"]["fork"])

        f = self.atlas_home / "atoms/repo_cards.jsonl"
        before = atoms.stamp(f)
        self.assertIn("inputs unchanged since", self.run_collector("repo_cards"))
        self.assertEqual(atoms.stamp(f), before)
        with sqlite3.connect(self.cards) as c:
            c.execute("INSERT INTO other VALUES (1)")
        self.assertIn("vs the last file 0 changed, 0 new, 0 gone, last file kept", self.run_collector("repo_cards"))
        self.assertEqual(atoms.stamp(f), before)
        with sqlite3.connect(self.cards) as c:
            c.execute("UPDATE repo_card SET stars = 99 WHERE full_name = 'Zeta/Repo'")
            c.execute("DELETE FROM repo_card WHERE full_name = 'beta/one'")
            c.execute("INSERT INTO repo_card VALUES ('c12', 'gamma/new', 1, NULL, NULL, NULL, NULL, '[]', 0, 0)")
        self.assertIn("vs the last file 1 changed, 1 new, 1 gone", self.run_collector("repo_cards"))
        self.assertIn("vs the last file 0 changed, 0 new, 0 gone", self.run_collector("repo_cards", "--full"))

    def test_a_login_two_people_hold_goes_to_the_first_person_by_rowid(self):
        people_db(
            self.people.with_name("tie.sqlite"),
            [("p:late", "Late", "human", "linked", None), ("p:early", "Early", "human", "linked", None)],
            [("p:early", "github_login", "@dup2", 1.0), ("p:late", "github_login", "dup2", 1.0)],
        )
        self.people.unlink()
        self.people.with_name("tie.sqlite").rename(self.people)
        identity_db(self.cards.with_name("tie.sqlite"), [("t", "dup2/x", 1, None, None, None, None, "[]", 0, 0)])
        self.cards.unlink()
        self.cards.with_name("tie.sqlite").rename(self.cards)
        self.run_collector("repo_cards")
        own = [a for a in self.load_atoms("repo_cards") if a["p"] == "owned_by"]
        self.assertEqual(own[0]["o"]["ids"]["people_v2"], "p:late")

    def test_people_v2_emits_identities_tiers_and_deduped_content(self):
        line = self.run_collector("people_v2")
        self.assertRegex(line, r"new file in \d+s \(people_v2\.sqlite staged [0-9.]+ GiB in \d+s\)")
        recs = self.load_atoms("people_v2")
        # Merged person excluded; bk: name formatted as "Thomas Jefferson"
        person_ids = {a["s"]["ids"].get("people_v2") for a in recs if a["p"] == "kind_of"}
        self.assertNotIn("gh:merged", person_ids)
        self.assertIn("gh:noids", person_ids)
        bk_ident = next(a for a in recs if a["s"]["ids"].get("people_v2") == "bk:jefferson, thomas|1743-1826" and a["p"] == "kind_of")
        self.assertEqual(bk_ident["s"]["name"], "Thomas Jefferson")
        # Tiers emitted separately
        tiers = {a["s"]["ids"]["people_v2"]: a["o"]["name"] for a in recs if a["o"]["name"].startswith("foundry_tier:")}
        self.assertEqual(tiers, {"gh:noids": "foundry_tier:B", "gh:zed": "foundry_tier:A"})
        # Book 1 is held in books.sqlite so skipped; Book 2 is NOT in books.sqlite so emitted
        book_gids = [a["o"]["ids"]["gutenberg"] for a in recs if a["p"] == "authored" and "gutenberg" in a["o"]["ids"]]
        self.assertEqual(book_gids, ["2"])
        # GitHub owner/author/org made_by and YouTube host/video links emitted
        self.assertTrue(any(a["p"] == "made_by" and a["o"]["ids"]["people_v2"] == "org:acme-corp" for a in recs))
        self.assertTrue(any(a["p"] == "hosts" and a["o"]["ids"].get("youtube_channel") == "UC" + "a" * 22 for a in recs))
        self.assertTrue(any(a["p"] == "appeared_in" and a["o"]["ids"].get("youtube_video") == "abcdefghijk" and a.get("at") == "2023-04-05" for a in recs))

        f = self.atlas_home / "atoms/people_v2.jsonl"
        before = atoms.stamp(f)
        self.assertIn("inputs unchanged since", self.run_collector("people_v2"))
        with sqlite3.connect(self.people) as c:
            c.execute("INSERT INTO other VALUES (1)")
        self.assertIn("same as the last file, kept it", self.run_collector("people_v2"))
        self.assertEqual(atoms.stamp(f), before)
        with sqlite3.connect(self.people) as c:
            c.execute("UPDATE person SET name = 'Amy B' WHERE person_id = 'gh:amy'")
            c.execute("INSERT INTO external_ids VALUES ('gh:noids', 'x_handle', 'noids', 1.0)")
        self.assertIn("new file", self.run_collector("people_v2"))

    def test_books_collector_offline_with_wikidata_cache_and_aliases(self):
        wd_csv = self.d / "wd.csv"
        wd_csv.write_text(
            "p,birth,label\n"
            "http://www.wikidata.org/entity/Q11812,1743-04-13T00:00:00Z,Thomas Jefferson\n"
            "http://www.wikidata.org/entity/Q5480359,1836-11-29T00:00:00Z,Francis Cowley Burnand\n"
            "http://www.wikidata.org/entity/Q1,1800-01-01T00:00:00Z,Ambiguous Name\n"
            "http://www.wikidata.org/entity/Q2,1800-01-01T00:00:00Z,Ambiguous Name\n",
            encoding="utf-8",
        )
        line = self.run_collector("books", "--no-wikidata", "--wikidata-cache", str(wd_csv))
        self.assertIn("3 books", line)
        self.assertIn("1 author credits joined by people_v2 id", line)
        self.assertIn("1 by Gutenberg agent", line)
        self.assertIn("2 carrying a Wikidata QID", line)
        recs = self.load_atoms("books")
        authored = [a for a in recs if a["p"] == "authored"]
        self.assertEqual(len(authored), 2)
        by_book = {a["o"]["ids"]["gutenberg"]: a["s"] for a in authored}
        self.assertEqual(by_book["1"]["name"], "Thomas Jefferson")
        self.assertEqual(by_book["1"]["ids"]["wikidata"], "Q11812")
        self.assertEqual(by_book["1"]["ids"]["people_v2"], "bk:jefferson, thomas|1743-1826")
        self.assertEqual(by_book["3"]["name"], "F. C. Burnand")
        self.assertEqual(by_book["3"]["ids"]["wikidata"], "Q5480359")
        self.assertIn("gutenberg_agent", by_book["3"]["ids"])
        # Passage counts attached to book 1, external archive book emitted
        book1 = next(a for a in recs if a["p"] == "kind_of" and a["s"]["ids"].get("gutenberg") == "1")
        self.assertEqual((book1["x"]["passages"], book1["x"]["words"]), (12, 4200))
        self.assertTrue(any(a.get("x", {}).get("source") == "internet_archive" for a in recs))
        # Catalogue alias emitted
        self.assertTrue(any(a.get("x", {}).get("alias") is True and a["s"]["name"] == "Jefferson, Thomas" for a in recs))

    def test_graph_import_resolves_claims_and_skips_group_credits(self):
        repo = self.d / "pg-repo"
        (repo / "graph").mkdir(parents=True)
        (repo / "watchlist").mkdir(parents=True)
        talk_dir = repo / "library" / "example-show" / "2026-06-01_abcdefghijk"
        talk_dir.mkdir(parents=True)
        (repo / "graph/orgs.jsonl").write_text(
            json.dumps({"slug": "example-labs", "name": "Example Labs", "url": "https://example.org", "group": "research"}) + "\n",
            encoding="utf-8",
        )
        (repo / "graph/feeds.jsonl").write_text(
            json.dumps({"slug": "example-show", "name": "Example Show", "kind": "podcast", "channel_id": "UC" + "b" * 22}) + "\n",
            encoding="utf-8",
        )
        (repo / "graph/people.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"slug": "alex-rivera", "name": "Alex Rivera", "orgs": [{"org": "example-labs", "role": "engineer"}], "feeds": ["example-show"]}),
                    json.dumps({"slug": "core-engineers", "name": "Core and partner engineers", "from": ["AI dev source map"]}),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (repo / "graph/accounts.jsonl").write_text(
            json.dumps({"person": "alex-rivera", "kind": "github", "url": "https://github.com/alexrivera"}) + "\n",
            encoding="utf-8",
        )
        (repo / "graph/aliases.json").write_text(
            json.dumps({"arivera": {"to": "alex-rivera", "why": "handle"}}), encoding="utf-8"
        )
        (talk_dir / "meta.json").write_text(
            json.dumps({"title": "Testing Talk", "date": "2026-06-01", "speakers": [{"slug": "arivera", "name": "Alex Rivera"}]}),
            encoding="utf-8",
        )
        (talk_dir / "claims.jsonl").write_text(
            "\n".join([json.dumps({"speaker": "arivera"}), json.dumps({"speaker": "unknown"})]) + "\n",
            encoding="utf-8",
        )
        line = self.run_collector("graph_import", "--repo", str(repo))
        self.assertIn("graph_import:", line)
        recs = self.load_atoms("graph_import")
        self.assertFalse(any(a["s"]["name"] == "Core and partner engineers" for a in recs))
        said = [a for a in recs if a["p"] == "said"]
        self.assertEqual(len(said), 1)
        self.assertEqual(said[0]["s"]["ids"]["slug"], "alex-rivera")
        self.assertEqual(said[0]["x"]["claims"], 2, "unknown speaker credited to only speaker on the talk")


class Inputs(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.patch = mock.patch.object(atoms, "ATOMS", self.d / "atoms")
        self.patch.start()
        (self.d / "atoms").mkdir()
        self.db = self.d / "in.sqlite"
        self.db.write_text("v1", encoding="utf-8")
        self.code = self.d / "code.py"
        self.code.write_text("# v1", encoding="utf-8")

    def tearDown(self):
        self.patch.stop()

    def inputs(self):
        return atoms.Inputs("t", [self.db], code=[self.code])

    def test_a_rewrite_within_one_tick_is_a_change(self):
        (self.d / "atoms/t.jsonl").write_text("atoms", encoding="utf-8")
        just_written(self.db)
        self.inputs().save(atoms=1)
        self.assertIsNotNone(self.inputs().unchanged())
        self.db.write_text("v2", encoding="utf-8")
        just_written(self.db)
        self.assertIsNone(self.inputs().unchanged())

    def test_a_file_that_has_settled_is_not_read_again(self):
        (self.d / "atoms/t.jsonl").write_text("atoms", encoding="utf-8")
        os.utime(self.db, (time.time() - 60,) * 2)
        with mock.patch.object(atoms, "sha256_file", side_effect=AssertionError("it was read")):
            self.inputs().save(atoms=1)
            self.assertIsNotNone(self.inputs().unchanged())

    def test_unchanged_holds_until_an_input_code_or_the_atoms_change(self):
        out = self.d / "atoms/t.jsonl"
        out.write_text("atoms", encoding="utf-8")
        self.assertIsNone(self.inputs().unchanged(), "never saved")
        self.inputs().save(atoms=1)
        self.assertEqual(self.inputs().unchanged()["atoms"], 1)
        self.assertIn(str(self.d / "in.sqlite-wal"), self.inputs().key["files"], "a database -wal is stamped too")
        with mock.patch.dict(os.environ, {"ATLAS_COLLECT_FULL": "1"}):
            self.assertIsNone(self.inputs().unchanged())
        self.db.write_text("v2", encoding="utf-8")
        self.assertIsNone(self.inputs().unchanged(), "an input changed")
        self.inputs().save(atoms=1)
        self.code.write_text("# v2", encoding="utf-8")
        self.assertIsNone(self.inputs().unchanged(), "the code changed")
        self.inputs().save(atoms=1)
        tmp = out.with_name("x")
        tmp.write_text("atoms", encoding="utf-8")
        tmp.replace(out)
        self.assertIsNone(self.inputs().unchanged(), "the atoms file was replaced")


class SourceCounts(unittest.TestCase):
    def test_counted_again_only_when_the_store_changes(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        cards = d / "domains/github/identity/identity.sqlite"
        identity_db(cards, CARDS[:3])
        counts_file = d / "counts.json"
        with mock.patch.dict(os.environ, {"ATLAS_DOMAINS_DIR": str(d / "domains")}):
            self.assertEqual(doctor.source_counts(counts_path=counts_file), {"repo_cards": 2})
            with mock.patch.object(doctor.sqlite3, "connect", side_effect=AssertionError("counted again")):
                self.assertEqual(doctor.source_counts(counts_path=counts_file), {"repo_cards": 2})
            with sqlite3.connect(cards) as c:
                c.execute("INSERT INTO repo_card VALUES ('n', 'new/one', 1, NULL, NULL, NULL, NULL, '[]', 0, 0)")
            self.assertEqual(doctor.source_counts(counts_path=counts_file), {"repo_cards": 3})


if __name__ == "__main__":
    unittest.main()
