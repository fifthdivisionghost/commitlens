import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from commitlens.analysis import analyze, is_excluded
from commitlens.cli import main
from commitlens.gitlog import FIELD_SEP, RECORD_SEP, parse_log, read_log, split_rename


class SplitRenameTest(unittest.TestCase):
    def test_plain_path(self):
        self.assertEqual(split_rename("src/app.py"), (None, "src/app.py"))

    def test_full_rename(self):
        self.assertEqual(split_rename("old.py => new.py"), ("old.py", "new.py"))

    def test_brace_rename(self):
        self.assertEqual(split_rename("src/{core => lib}/a.py"), ("src/core/a.py", "src/lib/a.py"))

    def test_brace_rename_into_parent(self):
        self.assertEqual(split_rename("src/{old => }/a.py"), ("src/old/a.py", "src/a.py"))

    def test_brace_rename_at_root(self):
        self.assertEqual(split_rename("{ => pkg}/a.py"), ("a.py", "pkg/a.py"))


class ParseLogTest(unittest.TestCase):
    def test_parses_numstat_and_binary(self):
        text = (
            f"{RECORD_SEP}abc{FIELD_SEP}Ada{FIELD_SEP}ADA@X.IO{FIELD_SEP}100\n\n"
            "3\t1\tsrc/a.py\n-\t-\tlogo.png\n"
            f"{RECORD_SEP}def{FIELD_SEP}Bob{FIELD_SEP}bob@x.io{FIELD_SEP}50\n"
        )
        commits = parse_log(text)
        self.assertEqual([c.sha for c in commits], ["abc", "def"])
        self.assertEqual(commits[0].email, "ada@x.io")
        self.assertEqual(commits[0].changes[0].churn, 4)
        self.assertTrue(commits[0].changes[1].binary)
        self.assertEqual(commits[1].changes, [])


class ExcludeTest(unittest.TestCase):
    def test_patterns(self):
        self.assertTrue(is_excluded("web/package-lock.json", ["package-lock.json"]))
        self.assertTrue(is_excluded("static/app.min.js", ["*.min.js"]))
        self.assertTrue(is_excluded("src/vendor/lib.js", ["vendor/*"]))
        self.assertFalse(is_excluded("src/vendors.py", ["vendor/*"]))


def git(repo, *args, author="Ada", email="ada@example.com", when=1_700_000_000):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": author,
        "GIT_COMMITTER_EMAIL": email,
        "GIT_AUTHOR_DATE": f"{when} +0000",
        "GIT_COMMITTER_DATE": f"{when} +0000",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def commit(repo, files, **who):
    for name, content in files.items():
        path = Path(repo, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "change", **who)


class RepoTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        git(self.repo, "init", "-q", "-b", "main")

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main([str(self.repo), "--color", "never", *args])
        return code, buf.getvalue()

    def test_empty_repo(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("no commits", out)

    def test_not_a_repo(self):
        with tempfile.TemporaryDirectory() as plain:
            self.assertEqual(main([plain]), 2)

    def test_hotspots_silos_and_bus_factor(self):
        ada = dict(author="Ada", email="ada@example.com")
        bob = dict(author="Bob", email="bob@example.com")
        for i in range(4):
            commit(self.repo, {"core.py": "x\n" * (i + 1)}, when=1_700_000_000 + i, **ada)
        commit(self.repo, {"util.py": "u\n"}, when=1_700_000_100, **bob)
        commit(self.repo, {"util.py": "u\n" + "v\n" * 5}, when=1_700_000_200, **ada)
        commit(self.repo, {"package-lock.json": "{}\n" * 500}, when=1_700_000_300, **bob)

        result = analyze(read_log(self.repo))
        self.assertEqual(result.total_commits, 7)
        self.assertEqual(result.hotspots[0].path, "core.py")
        self.assertEqual(result.hotspots[0].commits, 4)
        self.assertNotIn("package-lock.json", result.files)
        self.assertEqual([f.path for f in result.silos], ["core.py"])
        self.assertEqual(result.bus_factor, 1)
        self.assertEqual(result.bus_factor_authors, ["ada@example.com"])

    def test_rename_keeps_history(self):
        commit(self.repo, {"old.py": "a\nb\nc\nd\n"})
        commit(self.repo, {"old.py": "a\nb\nc\nd\ne\n"}, when=1_700_000_010)
        git(self.repo, "mv", "old.py", "new.py")
        git(self.repo, "commit", "-q", "-m", "rename", when=1_700_000_020)
        commit(self.repo, {"new.py": "a\nb\nc\nd\ne\nf\n"}, when=1_700_000_030)

        code, out = self.run_cli("--format", "json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        paths = {h["path"]: h["commits"] for h in data["hotspots"]}
        self.assertEqual(paths, {"new.py": 4})

    def test_deleted_files_hidden_by_default(self):
        commit(self.repo, {"keep.py": "1\n", "gone.py": "1\n"})
        Path(self.repo, "gone.py").unlink()
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "rm", when=1_700_000_050)

        _, out = self.run_cli("--format", "json")
        self.assertEqual([h["path"] for h in json.loads(out)["hotspots"]], ["keep.py"])
        _, out = self.run_cli("--format", "json", "--include-deleted")
        self.assertEqual(sorted(h["path"] for h in json.loads(out)["hotspots"]), ["gone.py", "keep.py"])

    def test_fail_under_and_formats(self):
        commit(self.repo, {"a.py": "1\n"})
        code, out = self.run_cli("--fail-under", "2")
        self.assertEqual(code, 1)
        self.assertIn("Bus factor: 1", out)
        code, out = self.run_cli("--format", "markdown")
        self.assertEqual(code, 0)
        self.assertIn("| `a.py` |", out)


if __name__ == "__main__":
    unittest.main()
