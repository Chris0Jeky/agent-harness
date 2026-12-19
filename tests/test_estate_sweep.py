"""The estate sweep audits remote default branches, changes no checkout and never hides a failure."""

import contextlib
from datetime import date
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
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
        self.assertEqual(list(self.out.glob("*.partial")), [])
        path = self.out / f"{as_of}.json"
        report = json.loads(path.read_text("utf-8")) if path.exists() else None
        return code, report, out.getvalue() + err.getvalue()

    def rules(self, findings):
        return {(f["rule"], f["path"]) for f in findings}

    def test_the_remote_default_branch_is_audited_not_the_checkout(self):
        clone = self.checkout("one", CLEAN)
        (clone / "AGENTS.md").write_text("unfinished local work\n", encoding="utf-8")
        (clone / "CLAUDE.md").write_text(SQUASH, encoding="utf-8")
        self.git(clone, "config", "fetch.prune", "true")
        refs = self.git(clone, "for-each-ref")
        index = (clone / ".git" / "index").read_bytes()
        status = self.git(clone, "status", "--porcelain")
        author = self.publish("one", {"AGENTS.md": SQUASH})
        self.git(author, "tag", "v1")
        code, report, text = self.run_sweep("--repo", f"one={clone}")
        self.assertEqual(code, 0, text)
        row = report["repositories"][0]
        self.assertEqual(row["commit"], self.git(author, "rev-parse", "HEAD"))
        self.assertEqual(
            self.rules(row["findings"]), {("merge-route", "AGENTS.md")}, text
        )
        self.assertEqual(self.git(clone, "for-each-ref"), refs)
        self.assertEqual((clone / ".git" / "index").read_bytes(), index)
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
        partial = {"schema": sweep.conformance.SCHEMA}
        fields = ("allowed", "counts", "files_scanned", "files_skipped_large", "frozen")
        malformed = {**partial, **dict.fromkeys(fields), "findings": [{"rule": "r"}]}
        for body in (
            "import sys; sys.exit(2)",
            "print('{}')",
            "print('no json')",
            f"print({json.dumps(partial)!r})",
            f"print({json.dumps(malformed)!r})",
        ):
            broken.write_text(body, encoding="utf-8")
            with mock.patch.object(sweep, "AUDIT", broken):
                code, report, text = self.run_sweep("--repo", f"one={clone}")
            self.assertEqual(code, 2, body)
            error = report["repositories"][0]["error"]
            self.assertRegex(error, "audit|internal error", body)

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
        registry.write_text(
            json.dumps({"repositories": [rows[0], rows[0]]}), encoding="utf-8"
        )
        code, _, text = self.run_sweep("--registry", str(registry), "--host", "here")
        self.assertEqual(code, 2)
        self.assertIn("listed twice", text)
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
        self.assertFalse((self.root / "out.md").exists())
        sweep._write(root, "a.md", b"x", 1)
        with self.assertRaises(sweep.SweepError):  # never one file over another
            sweep._write(root, "a.md", b"y", 1)

    def test_a_hung_child_tree_ends_at_the_timeout(self):
        child = "import time; time.sleep(60)"
        parent = (
            "import subprocess, sys; "
            f"subprocess.run([sys.executable, '-c', {child!r}])"
        )
        start = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            sweep.run([sys.executable, "-c", parent], 3, dict(os.environ))
        self.assertLess(time.monotonic() - start, 45)

    def test_repeats_and_findings_without_an_excerpt_are_told_apart(self):
        def finding(line, excerpt="", detail="d"):
            return {
                "rule": "r",
                "path": "p",
                "line": line,
                "excerpt": excerpt,
                "detail": detail,
            }

        one, two = finding(1, "same"), finding(9, "same")
        self.assertEqual(sweep.surplus([one, two], [one]), [two])
        self.assertEqual(sweep.surplus([two], [one]), [])
        tier, merge = finding(0, detail="tier"), finding(0, detail="merge")
        self.assertEqual(sweep.surplus([merge], [tier]), [merge])

    def test_a_frozen_repository_is_neither_resolved_nor_a_baseline(self):
        found = {"rule": "r", "path": "p", "line": 1, "excerpt": "e", "detail": "d"}

        def report(as_of, status, findings):
            row = {"id": "one", "status": status, "findings": findings}
            return {"as_of": as_of, "repositories": [row]}

        audited, frozen = (
            report(WEEK_1, "audited", [found]),
            report(WEEK_2, "frozen", []),
        )
        row = {"id": "one", "status": "frozen", "findings": []}
        sweep.compare(row, [audited])
        self.assertEqual((row["compared_with"], row["resolved"]), (None, None))
        row = {"id": "one", "status": "audited", "findings": [found]}
        sweep.compare(row, [frozen, audited])
        self.assertEqual((row["compared_with"], row["new"]), (WEEK_1, []))

    def test_only_the_remotes_own_head_counts(self):
        clone = self.checkout("one", CLEAN)
        sha = self.git(clone, "rev-parse", "HEAD")
        (clone / "sub").mkdir()
        with self.assertRaisesRegex(sweep.SweepError, "inside another"):
            sweep.remote_head(clone / "sub")
        answers = {"rev-parse": b"\n", "ls-remote": f"{sha}\trefs/x/HEAD\n".encode()}
        with mock.patch.object(sweep, "git", lambda _, name, *a, **k: answers[name]):
            with self.assertRaisesRegex(sweep.SweepError, "no default branch"):
                sweep.remote_head(clone)

    def test_the_export_gives_the_findings_of_a_real_checkout(self):
        tier = json.dumps({**json.loads(TIER), "human_todo": "TODO.org"})
        clone = self.checkout(
            "one",
            {
                ".agent-harness/tier.json": tier,
                "TODO.org": "- [ ] an open item\n",
                "CLAUDE.md": SQUASH,
                "node_modules/x/README.md": SQUASH,
                ".claude/settings.json": '{"defaultMode": "bypassPermissions"}\n',
            },
        )
        target = self.root / "export"
        target.mkdir()
        sweep.export(clone, "HEAD", target)
        self.assertFalse((target / "node_modules").exists())
        as_of = date.fromisoformat(WEEK_1)
        direct, exported = sweep.run_audit(clone, as_of), sweep.run_audit(target, as_of)
        self.assertEqual(exported["findings"], direct["findings"])
        self.assertLessEqual(
            {"human-todo-untracked", "merge-route", "agents-missing"},
            {f["rule"] for f in exported["findings"]},
        )

    def test_the_declared_todo_is_found_in_every_encoding_the_audit_reads(self):
        text = json.dumps({"human_todo": "./notes\\TODO.org"})
        for encoding in ("utf-8", "utf-8-sig", "utf-16"):
            found = sweep.declared_todo([text.encode(encoding)])
            self.assertEqual(found, {"notes/TODO.org"}, encoding)
        self.assertEqual(sweep.declared_todo([b"\0", b"{", b"[]"]), set())

    def test_a_same_day_rerun_keeps_what_it_did_not_audit(self):
        one = self.checkout("one", {**CLEAN, "CLAUDE.md": SQUASH})
        two = self.checkout("two", CLEAN)
        both = ("--repo", f"one={one}", "--repo", f"two={two}")
        _, first, _ = self.run_sweep(*both)
        code, second, _ = self.run_sweep("--repo", f"two={two}")
        self.assertEqual((code, second["repositories"]), (0, first["repositories"]))
        self.git(one, "remote", "set-url", "origin", str(self.root / "gone"))
        code, third, text = self.run_sweep("--repo", f"one={one}")
        self.assertEqual(code, 2)
        row = third["repositories"][0]
        self.assertEqual(row["findings"], first["repositories"][0]["findings"])
        self.assertIn("git ls-remote", row["rerun_error"])
        self.assertIn("RERUN FAILED  one", text)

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
