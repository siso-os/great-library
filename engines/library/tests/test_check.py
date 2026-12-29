"""Each rule is tried against a fault planted in a copy of the repository. A rule that misses its fault fails here."""
import atexit
import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check  # noqa: E402
import library  # noqa: E402
import schema  # noqa: E402

AT = "@"  # planted values are put together here so that this file holds no leak of its own
LEAKS = {
    "a home path": "/" + "Users/ada/notes",
    "a Linux home path": "/" + "home/ada/notes",
    "a disk path": "/" + "Volumes/backup-1/x",
    "an email": "ada" + AT + "company.io",
    "a private address": ".".join(["192", "168", "1", "20"]),
    "a ten-net address": ".".join(["10", "0", "0", "5"]),
    "a tailnet address": ".".join(["100", "101", "5", "9"]),
    "a phone number": "+44 " + "7700 900 123",
    "a private key": "-----BEGIN RSA PRIVATE " + "KEY-----",
    "a GitHub token": "gh" + "p_" + "a1" * 18,
    "an AWS key": "AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "a password in a link": "postgres://ada:" + "hunter2" + AT + "db.internal/x",
}
CLEAN = ["ada@example.com", "you@mail.example", "/" + "Users/example/x", "/" + "home/user/x", "127.0.0.1", "8.8.8.8", "version 1.2.3.4",
         "2026-12-26", "https://user.github.io/x", "uses: actions/checkout@v4.2.2", "+1.5 points", "1,080 questions"]


class Leaks(unittest.TestCase):
    def test_every_kind_of_leak_is_caught_and_never_repeated(self):
        for name, value in LEAKS.items():
            with self.subTest(name):
                found = check.leaks(f"ok\nsee {value} here")
                self.assertTrue(found and found[0][0] == 2, name)
                self.assertNotIn(value, str(found))

    def test_ordinary_text_passes(self):
        for value in CLEAN:
            with self.subTest(value):
                self.assertEqual(check.leaks(f"see {value} here"), [])

    def test_private_words_match_whole_words(self):
        self.assertTrue(check.leaks("the Acme deal", ["acme"]))
        self.assertEqual(check.leaks("the acmeist poets", ["acme"]), [])


def _clone_dir(src, dst):
    proc = subprocess.run(["cp", "--reflink=auto", "-a", str(src), str(dst)], capture_output=True, check=False)
    if proc.returncode != 0:
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)


def _build_planted_template(root):
    for p in check.tracked(schema.ROOT):
        if p.startswith(("engines/ui-hub/", "engines/people-graph/", "engines/books/")) and not p.endswith(("README.md", "package.json")):
            continue
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(schema.ROOT / p, root / p)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


@functools.lru_cache(maxsize=1)
def _planted_template():
    shared = os.environ.get("GL_TEST_SHARED_CACHE")
    if shared and fcntl is not None:
        cache_dir = Path(shared)
        target = cache_dir / "planted-repo"
        if (target / ".git").is_dir():
            return target
        with open(cache_dir / "planted-repo.lock", "w", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            if not (target / ".git").is_dir():
                staging = cache_dir / f"planted-repo-staging-{os.getpid()}"
                _build_planted_template(staging)
                os.replace(staging, target)
            return target
    tmp = tempfile.mkdtemp(prefix="gl-planted-template-")
    atexit.register(shutil.rmtree, tmp, True)
    return _build_planted_template(Path(tmp) / "r")


class Planted(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "r"
        _clone_dir(_planted_template(), self.root)

    def found(self, rule):
        return check.CHECKS[rule](self.root, check.tracked(self.root))

    def edit(self, path, change):
        data = json.loads((self.root / path).read_text())
        change(data)
        (self.root / path).write_text(json.dumps(data))

    def caught(self, rule, word):
        found = self.found(rule)
        self.assertTrue(any(word in f for f in found), f"{rule} missed it: {found}")

    def test_the_copy_is_clean_before_anything_is_planted(self):
        for rule in check.CHECKS:
            self.assertEqual(self.found(rule), [], rule)

    def test_a_seventh_folder(self):
        (self.root / "extra").mkdir()
        (self.root / "extra/x.md").write_text("x")
        self.caught("layout", "extra/")

    def test_a_missing_shelf(self):
        shutil.rmtree(self.root / "catalogs/ideas")
        self.caught("layout", "ideas")

    def test_using_the_archive(self):
        (self.root / "engines/library2.py").write_text("from _archive import old\n")
        self.caught("layers", "_archive")

    def test_running_an_archived_file(self):
        (self.root / "engines/run.sh").write_text("source ../_archive/2026/x\n")
        self.caught("layers", "_archive")

    def test_code_on_a_shelf(self):
        (self.root / "catalogs/books/x.py").write_text("x = 1\n")
        self.caught("layers", "holds no code")

    def test_an_engine_using_the_web(self):
        (self.root / "engines/x.ts").write_text('import a from "../web/a.ts";\n')
        self.caught("layers", "later layer")

    def test_shipping_to_clients(self):
        self.edit("layers.json", lambda d: d.update(ships_to_clients=True))
        self.caught("layers", "ship")

    def test_a_shelf_outside_the_licence_fence(self):
        self.edit("catalogs/books/manifest.json", lambda d: d.update(licence="GPL-3.0"))
        self.caught("licences", "GPL-3.0")

    def test_copying_files_into_a_shelf_that_may_only_point(self):
        (self.root / "catalogs/software-hub/projects.tsv").write_text("id\n")
        self.caught("licences", "more than a pointer")

    def test_an_entry_outside_the_licence_fence(self):
        for bad_spdx in ("MPL-2.0", "AGPL-3.0", "BUSL-1.1", "FSL-1.1-Apache-2.0"):
            with self.subTest(spdx=bad_spdx):
                (self.root / "catalogs/ui-hub/part.json").write_text(json.dumps({"license": bad_spdx}))
                self.caught("licences", bad_spdx)
        (self.root / "catalogs/ui-hub/part.json").unlink()

    def test_planted_client_promotion_licences_rejected_in_manifests_and_sources(self):
        for bad_spdx in ("MPL-2.0", "AGPL-3.0", "BUSL-1.1", "FSL-1.1-Apache-2.0"):
            with self.subTest(spdx=bad_spdx):
                self.edit("catalogs/books/manifest.json", lambda d, s=bad_spdx: d.update(licence=s))
                self.caught("licences", bad_spdx)
                self.edit("SOURCES.json", lambda d, s=bad_spdx: d["sources"][0].update(licence=s))
                self.caught("sources", bad_spdx)

    def test_widening_the_licence_fence(self):
        self.edit("schemas/licence-allowlist.json", lambda d: d["allowed"].append("CC-BY-4.0"))
        self.caught("licences", "fence")

    def test_reintroducing_mpl_into_allowed_is_caught(self):
        self.edit("schemas/licence-allowlist.json", lambda d: d["allowed"].append("MPL-2.0"))
        self.caught("licences", "MPL-2.0")

    def test_client_promotion_helper_strict_permissive_only(self):
        for ok_spdx in ("MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "CC0-1.0"):
            with self.subTest(allowed=ok_spdx):
                self.assertTrue(check.is_client_promotable(ok_spdx, self.root))
        for bad_spdx in ("MPL-2.0", "AGPL-3.0", "BUSL-1.1", "FSL-1.1-Apache-2.0", "GPL-3.0", "CC-BY-4.0", ""):
            with self.subTest(rejected=bad_spdx):
                self.assertFalse(check.is_client_promotable(bad_spdx, self.root))
                ok, reason = check.check_client_promotion_licence(
                    bad_spdx,
                    json.loads((self.root / "schemas/licence-allowlist.json").read_text()),
                )
                self.assertFalse(ok)
                self.assertTrue(reason)

    def test_a_short_commit(self):
        self.edit("SOURCES.json", lambda d: d["sources"][0].update(commit="abc123"))
        self.caught("sources", "commit")

    def test_a_file_with_no_source(self):
        (self.root / "engines/new").mkdir()
        (self.root / "engines/new/x.py").write_text("x = 1\n")
        self.caught("sources", "no listed source")

    def test_copying_what_the_audit_held(self):
        self.edit("SOURCES.json", lambda d: d["sources"][0]["pii_audit"].update(status="held"))
        self.caught("sources", "held")

    def test_a_question_count_that_is_wrong(self):
        self.edit("catalogs/god-questions/manifest.json", lambda d: d.update(entries=1))
        self.caught("entries", "manifest says 1")

    def test_a_leak_in_any_file(self):
        (self.root / "docs/note.md").write_text("see " + LEAKS["a home path"])
        self.caught("privacy", "docs/note.md:1")

    def test_a_file_nobody_can_read(self):
        (self.root / "docs/x.bin").write_bytes(b"\xff\xfe\x00\x81")
        self.caught("privacy", "cannot be read")

    def test_a_picture(self):
        (self.root / "docs/x.png").write_bytes(b"\x89PNG")
        self.caught("privacy", "picture")

    def test_a_broken_link(self):
        (self.root / "docs/note.md").write_text("[a](gone.md)")
        self.caught("links", "gone.md")

    def test_a_check_that_cannot_run_is_a_failure(self):
        (self.root / "layers.json").write_text("{")
        self.assertIn("could not run", check.run(self.root)[1]["layers"][0])


class Search(unittest.TestCase):
    def test_nothing_known_finds_nothing(self):
        self.assertEqual(library.find("zzqxj"), [])

    def test_every_entry_can_be_opened(self):
        for where, _, _ in library.records():
            self.assertTrue(library.opened(where))

    def test_an_unknown_schema_word_is_an_error(self):
        with self.assertRaises(ValueError):
            schema.errors(1, {"maximum": 3})


if __name__ == "__main__":
    unittest.main()
