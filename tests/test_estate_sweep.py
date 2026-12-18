"""The estate sweep audits remote default branches, changes no checkout and never hides a failure."""

import contextlib
from datetime import date
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "estate_sweep.py"
SPEC = importlib.util.spec_from_file_location("estate_sweep", SCRIPT)
sweep = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sweep)

WEEK_1, WEEK_2 = "2026-12-14", "2026-12-21"
TIER = json.dumps(
    {
        "tier": 1,
        "authority": {"push": "free", "merge": "free"},
        "last_reviewed": "2026-12-01",
        "human_todo": None,
    }
)
CLEAN = {
    ".agent-harness/tier.json": TIER,
    "AGENTS.md": "# Agents\n\nMerge through estate_merge.py.\n",
}
SQUASH = "# Agents\n\nMerge with `gh pr merge --squash 12`.\n"


class SweepTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        env = {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def git(self, folder, *args):
        return subprocess.run(
            ["git", "-C", str(folder), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def publish(self, name, files):
        """Commit ``files`` to the remote of ``name`` only; its checkout is not told."""
        author = self.root / f"{name}-author"
        if not author.exists():
            author.mkdir()
            self.git(author, "init", "-q", "-b", "trunk")
        for rel, text in files.items():
            path = author / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.git(author, "add", "-A")
        self.git(author, "commit", "-q", "-m", "change")
        return author

    def checkout(self, name, files):
        author = self.publish(name, files)
        clone = self.root / name
        subprocess.run(
            ["git", "clone", "-q", str(author), str(clone)],
            check=True,
            capture_output=True,
        )
        return clone

    def run_sweep(self, *args, as_of=WEEK_1):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sweep.main(["--out", str(self.out), "--as-of", as_of, *args])
        path = self.out / f"{as_of}.json"
        report = json.loads(path.read_text("utf-8")) if path.exists() else None
        return code, report, out.getvalue() + err.getvalue()

    def rules(self, findings):
        return {(f["rule"], f["path"]) for f in findings}

    def test_the_remote_default_branch_is_audited_not_the_checkout(self):
        clone = self.checkout("one", CLEAN)
        (clone / "AGENTS.md").write_text("unfinished local work\n", encoding="utf-8")
        (clone / "CLAUDE.md").write_text(SQUASH, encoding="utf-8")
        refs = self.git(clone, "for-each-ref")
        status = self.git(clone, "status", "--porcelain")
        author = self.publish("one", {"AGENTS.md": SQUASH})
        code, report, text = self.run_sweep("--repo", f"one={clone}")
        self.assertEqual(code, 0, text)
        row = report["repositories"][0]
        self.assertEqual(row["commit"], self.git(author, "rev-parse", "HEAD"))
        self.assertEqual(
            self.rules(row["findings"]), {("merge-route", "AGENTS.md")}, text
        )
        self.assertEqual(self.git(clone, "for-each-ref"), refs)
        self.assertEqual(self.git(clone, "status", "--porcelain"), status)
        self.assertFalse((clone / ".git" / "FETCH_HEAD").exists())

    def test_new_and_resolved_findings_since_the_last_audit(self):
        clone = self.checkout("one", {**CLEAN, "CLAUDE.md": SQUASH})
        _, first, text = self.run_sweep("--repo", f"one={clone}")
        self.assertIsNone(first["repositories"][0]["compared_with"])
        self.assertIn("first audit", text)
        # CLAUDE.md's finding only moves down a line; AGENTS.md gains one
        self.publish("one", {"CLAUDE.md": "\n" + SQUASH, "AGENTS.md": SQUASH})
        _, second, text = self.run_sweep("--repo", f"one={clone}", as_of=WEEK_2)
        row = second["repositories"][0]
        self.assertEqual(row["compared_with"], WEEK_1)
        self.assertEqual(self.rules(row["new"]), {("merge-route", "AGENTS.md")})
        self.assertEqual(row["resolved"], [])
        self.publish("one", {"CLAUDE.md": "# fine\n", "AGENTS.md": CLEAN["AGENTS.md"]})
        _, third, text = self.run_sweep("--repo", f"one={clone}", as_of="2026-12-28")
        row = third["repositories"][0]
        self.assertEqual((row["findings"], row["new"]), ([], []))
        self.assertEqual(
            self.rules(row["resolved"]),
            {("merge-route", "AGENTS.md"), ("merge-route", "CLAUDE.md")},
        )
        self.assertIn("resolved 2", text)

    def test_a_failed_week_is_loud_and_skipped_by_the_comparison(self):
        clone = self.checkout("one", {**CLEAN, "CLAUDE.md": SQUASH})
        other = self.checkout("two", CLEAN)
        self.run_sweep("--repo", f"one={clone}")
        both = ("--repo", f"one={clone}", "--repo", f"two={other}")
        url = self.git(clone, "remote", "get-url", "origin")
        self.git(clone, "remote", "set-url", "origin", str(self.root / "gone"))
        code, report, text = self.run_sweep(*both, as_of=WEEK_2)
        self.assertEqual(code, 1)
        self.assertEqual(
            [r["status"] for r in report["repositories"]], ["failed", "audited"]
        )
        self.assertIn("1 FAILED", text)
        self.assertIn("FAILED  one: git ls-remote", text)
        self.git(clone, "remote", "set-url", "origin", url)
        code, report, _ = self.run_sweep(*both, as_of="2026-12-28")
        self.assertEqual(code, 0)
        row = report["repositories"][0]
        self.assertEqual((row["compared_with"], row["new"]), (WEEK_1, []))

    def test_nothing_audited_is_an_error(self):
        code, report, text = self.run_sweep("--repo", f"one={self.root / 'none'}")
        self.assertEqual(code, 2)
        self.assertEqual(report["repositories"][0]["status"], "failed")
        self.assertIn("no checkout", text)
        for args in ((), ("--repo", "one"), ("--repo", "a=x", "--skip", "b")):
            self.assertEqual(self.run_sweep(*args, as_of=WEEK_2)[0], 2, args)
        self.assertFalse((self.out / f"{WEEK_2}.json").exists())

    def test_an_audit_that_cannot_run_fails_its_repository(self):
        clone = self.checkout("one", CLEAN)
        broken = self.root / "broken.py"
        for body in ("import sys; sys.exit(2)", "print('{}')", "print('no json')"):
            broken.write_text(body, encoding="utf-8")
            with mock.patch.object(sweep, "AUDIT", broken):
                code, report, text = self.run_sweep("--repo", f"one={clone}")
            self.assertEqual(code, 2, body)
            self.assertIn("audit", report["repositories"][0]["error"], body)

    def test_registry_host_paths_skips_and_frozen(self):
        one = self.checkout("one", CLEAN)
        ice = self.checkout(
            "ice",
            {**CLEAN, ".agent-harness/tier.json": '{"tier": 0}', "CLAUDE.md": SQUASH},
        )
        registry = self.root / "estate.json"
        rows = [
            {"id": "one", "paths": {"here": str(one)}},
            {"id": "ice", "paths": {"here": str(ice)}},
            {"id": "away", "paths": {"there": "x"}},
            {"id": "left-out", "paths": {"here": "x"}},
        ]
        registry.write_text(json.dumps({"repositories": rows}), encoding="utf-8")
        args = ("--registry", str(registry), "--host", "here", "--skip", "left-out")
        code, report, text = self.run_sweep(*args)
        self.assertEqual(code, 0, text)
        self.assertEqual(
            {r["id"]: r["status"] for r in report["repositories"]},
            {"one": "audited", "ice": "frozen"},
        )
        self.assertEqual(report["not_on_this_host"], ["away"])
        self.assertIn("skipped by request: left-out", text)
        self.assertEqual(self.run_sweep(*args, "--repo", f"one={one}")[0], 2)
        registry.write_text('{"repositories": [{"id": "x"}]}', encoding="utf-8")
        self.assertEqual(self.run_sweep("--registry", str(registry))[0], 2)

    def test_large_files_are_reported_and_links_are_files(self):
        big = "x" * (sweep.conformance.MAX_BYTES + 1)
        author = self.publish("one", {**CLEAN, "big.md": big, "pic.png": "x"})
        blob = self.git(author, "hash-object", "-w", "AGENTS.md")
        self.git(
            author, "update-index", "--add", "--cacheinfo", f"120000,{blob},LINK.md"
        )
        self.git(author, "commit", "-q", "-m", "link")
        clone = self.root / "one"
        subprocess.run(
            ["git", "clone", "-q", "--no-checkout", str(author), str(clone)], check=True
        )
        target = self.root / "export"
        target.mkdir()
        self.assertEqual(sweep.export(clone, "HEAD", target), 4)
        self.assertTrue((target / "LINK.md").is_file())
        self.assertFalse((target / "LINK.md").is_symlink())
        self.assertFalse((target / "pic.png").exists())
        _, report, text = self.run_sweep("--repo", f"one={clone}")
        self.assertEqual(report["repositories"][0]["files_skipped_large"], ["big.md"])
        self.assertIn("1 file(s) too large to scan", text)

    def test_no_file_leaves_the_export_folder(self):
        root = (self.root / "export").resolve()
        root.mkdir()
        for rel in ("../out.md", "a:b.md"):
            with self.assertRaises(sweep.SweepError):
                sweep._write(root, rel, b"x", 1)
        self.assertEqual(list(root.iterdir()), [])

    def test_same_day_rerun_is_not_its_own_baseline(self):
        clone = self.checkout("one", CLEAN)
        self.run_sweep("--repo", f"one={clone}")
        (self.out / "2026-12-07.json").write_text("{", encoding="utf-8")
        _, report, _ = self.run_sweep("--repo", f"one={clone}")
        self.assertIsNone(report["repositories"][0]["compared_with"])
        self.assertEqual(
            sweep.earlier_reports(self.out, date.fromisoformat(WEEK_1)), []
        )


if __name__ == "__main__":
    unittest.main()
