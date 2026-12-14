import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from commitlens.analysis import analyze, is_bot, is_excluded, matches_author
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



class BotDetectionTest(unittest.TestCase):
    def test_bots(self):
        for name, email in [
            ("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com"),
            ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com"),
            ("renovate", "bot@renovateapp.com"),
            ("BrewTestBot", "1589480+BrewTestBot@users.noreply.github.com"),
            ("Release Bot", "release@example.com"),
            ("ci_bot", "ci@example.com"),
            ("Deploy", "deploy-bot@example.com"),
            ("Weblate", "noreply@weblate.org"),
        ]:
            with self.subTest(name=name):
                self.assertTrue(is_bot(name, email))

    def test_humans(self):
        for name, email in [
            ("Ada Lovelace", "ada@example.com"),
            ("Sam Talbot", "talbot@example.com"),
            ("Abbott", "abbott@example.com"),
            ("Bota Nurlan", "bota@example.com"),
            ("Robotics Team Lead", "lead@robot.io"),
            ("Jo", "12345+jo@users.noreply.github.com"),
        ]:
            with self.subTest(name=name):
                self.assertFalse(is_bot(name, email))

    def test_matches_author(self):
        self.assertTrue(matches_author("Ada", "ada@corp.com", ["*@corp.com"]))
        self.assertTrue(matches_author("Release Robot", "r@x.io", ["release*"]))
        self.assertFalse(matches_author("Ada", "ada@corp.com", ["bob*"]))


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
        self.assertEqual(result.orphaned_files, 2)

        _, out = self.run_cli("--format", "json")
        bus = json.loads(out)["bus_factor"]
        self.assertEqual(bus["value"], 1)
        self.assertEqual(bus["orphaned_files"], 2)
        self.assertEqual(bus["knowledge_share"], 0.2)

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

    def test_bots_skipped_by_default(self):
        human = dict(author="Ada", email="ada@example.com")
        bot = dict(author="dependabot[bot]", email="49699333+dependabot[bot]@users.noreply.github.com")
        commit(self.repo, {"app.py": "1\n", "requirements.txt": "a==1\n"}, **human)
        for i in range(3):
            commit(self.repo, {"requirements.txt": f"a=={i + 2}\n"}, when=1_700_000_100 + i, **bot)

        code, out = self.run_cli("--format", "json")
        data = json.loads(out)
        self.assertEqual(data["commits"], 1)
        self.assertEqual(data["skipped"], {"commits": 3, "authors": ["dependabot[bot]"]})
        self.assertEqual([c["name"] for c in data["contributors"]], ["Ada"])
        self.assertEqual(next(h for h in data["hotspots"] if h["path"] == "requirements.txt")["commits"], 1)

        _, out = self.run_cli()
        self.assertIn("skipped 3 commits by dependabot[bot]", out)

        _, out = self.run_cli("--format", "json", "--include-bots")
        data = json.loads(out)
        self.assertEqual(data["commits"], 4)
        self.assertEqual(data["skipped"]["commits"], 0)

    def test_exclude_author(self):
        commit(self.repo, {"a.py": "1\n"}, author="Ada", email="ada@example.com")
        commit(self.repo, {"b.py": "1\n"}, author="Bob", email="bob@contractor.io", when=1_700_000_010)
        _, out = self.run_cli("--format", "json", "--exclude-author", "*@contractor.io")
        data = json.loads(out)
        self.assertEqual([c["name"] for c in data["contributors"]], ["Ada"])
        self.assertEqual(data["skipped"]["authors"], ["Bob"])

    def test_only_bots_in_range(self):
        commit(self.repo, {"a.py": "1\n"}, author="renovate[bot]", email="bot@renovateapp.com")
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("no commits in the selected range (skipped 1 commit by renovate[bot])", out)

    def test_html_report(self):
        ada = dict(author="Ada & Co", email="ada@example.com")
        for i in range(3):
            commit(self.repo, {"src/<b>core</b>.py": "x\n" * (i + 1)}, when=1_700_000_000 + i, **ada)
        out_file = Path(self.repo, "report.html")
        code, out = self.run_cli("-o", str(out_file))  # format comes from the extension
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        html = out_file.read_text()
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn('<html lang="en">', html)
        self.assertIn("Ada &amp; Co", html)
        self.assertIn("3 commits by 1 author, 1 file<", html)
        self.assertIn("src/<wbr>&lt;b&gt;core&lt;/<wbr>b&gt;.py", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("\u2014", html)  # no em dashes
        self.assertIn('class="figure">1<', html)
        # One author: an expected bus factor of 1, no alarm colour, no silos table.
        self.assertIn('<p class="risk">Single author</p>', html)
        self.assertIn("All counted commits are by Ada &amp; Co", html)
        self.assertNotIn("verdict at-risk", html)
        self.assertNotIn("bar hot", html)
        self.assertNotIn('id="silos"', html)
        self.assertNotIn('href="#silos"', html)
        for anchor in ("hotspots", "contributors", "method"):
            self.assertIn(f'href="#{anchor}"', html)
            self.assertIn(f'id="{anchor}"', html)

    def test_html_multi_author_finding(self):
        commit(self.repo, {"a.py": "1\n" * 10}, author="Ada", email="ada@example.com")
        commit(self.repo, {"b.py": "1\n" * 10}, author="Bob", email="bob@example.com", when=1_700_000_010)
        _, html = self.run_cli("--format", "html")
        self.assertIn("files would have nobody", html)
        self.assertIn('href="#silos"', html)
        self.assertIn('id="silos"', html)
        self.assertNotIn("Single author", html)

    def test_html_empty_repo(self):
        code, out = self.run_cli("--format", "html")
        self.assertEqual(code, 0)
        self.assertIn("No commits to report", out)
        self.assertNotIn('href="#hotspots"', out)

    def test_output_write_error(self):
        commit(self.repo, {"a.py": "1\n"})
        code, _ = self.run_cli("-o", str(Path(self.repo, "missing-dir", "r.html")))
        self.assertEqual(code, 2)

    def test_single_author_text_and_plurals(self):
        commit(self.repo, {"a.py": "1\n"}, author="Ada", email="ada@example.com")
        _, out = self.run_cli()
        self.assertIn("1 commit · 1 author · 1 file ·", out)
        self.assertIn("Bus factor: 1  (single author)", out)
        self.assertIn("All counted commits are by Ada", out)
        self.assertNotIn("high risk", out)
        self.assertNotIn("Knowledge silos", out)
        _, md = self.run_cli("--format", "markdown")
        self.assertIn("1 commit · 1 author · 1 file", md)
        self.assertNotIn("### Knowledge silos", md)
        _, js = self.run_cli("--format", "json")
        self.assertTrue(json.loads(js)["bus_factor"]["single_author"])

    def test_multi_author_plurals_and_silos_kept(self):
        commit(self.repo, {"a.py": "1\n", "b.py": "1\n"}, author="Ada", email="ada@example.com")
        commit(self.repo, {"b.py": "2\n"}, author="Bob", email="bob@example.com", when=1_700_000_010)
        _, out = self.run_cli()
        self.assertIn("2 commits · 2 authors · 2 files ·", out)
        self.assertIn("Knowledge silos", out)
        self.assertNotIn("single author", out)
        _, js = self.run_cli("--format", "json")
        self.assertFalse(json.loads(js)["bus_factor"]["single_author"])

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
