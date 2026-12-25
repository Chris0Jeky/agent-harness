"""Synthetic swarm runs roots for the outcome ledger; no live receipts, no network."""

import datetime as dt
import hashlib
import importlib.util
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest import mock

MODULE = Path(__file__).resolve().parents[1] / "scripts" / "outcome_ledger.py"
spec = importlib.util.spec_from_file_location("outcome_ledger", MODULE)
ledger = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ledger)

OBSERVED = "2026-09-27T12:00:00+00:00"
BASE = "b" * 40


def receipt(recipe="bug-hunt", mode="lens", findings=(), status="completed", **extra):
    data = {
        "schema_version": 2,
        "runtime": "muse",
        "model": "muse-spark-1.3-contributor",
        "effort": "high",
        "mode": mode,
        "recipe": recipe,
        "status": status,
        "terminal_reason": (
            None
            if status == "completed"
            else "model stream idle timeout after 180000ms"
        ),
        "exit_code": 0,
        "elapsed_seconds": 100.0,
        "started_at": "2026-09-26T10:00:00+00:00",
        "worktree": {"base": BASE},
        "report_status": "ok",
        "integrity": "ok",
        "report": (
            {"findings": list(findings), "summary": "s"}
            if mode == "lens"
            else {"status": "done"}
        ),
        "verify": None,
        "measured": {"tool_failure_count": 0},
    }
    data.update(extra)
    return data


def finding(claim, file="src/a.py", line=10, severity="high"):
    return {
        "claim": claim,
        "evidence": "trace " + claim,
        "file": file,
        "line": line,
        "severity": severity,
    }


class Root:
    """A disposable runs root: <root>/<lane>/state/waves/<NNN>/run/<job>/result.json."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "runs"
        self.path.mkdir()

    def cleanup(self):
        self._tmp.cleanup()

    def put(self, lane, wave, job, data):
        target = self.path / lane / "state" / "waves" / wave / "run" / job
        target.mkdir(parents=True, exist_ok=True)
        (target / "result.json").write_text(
            data if isinstance(data, str) else json.dumps(data), encoding="utf-8"
        )

    def coordinator(self, lane, items, turns=()):
        target = self.path / lane / "coordinator"
        target.mkdir(parents=True, exist_ok=True)
        state = {
            "items": items,
            "turns": list(turns),
            "seen_waves": [],
            "workers": {},
            "retired": [],
        }
        (target / "state.json").write_text(json.dumps(state), encoding="utf-8")

    def tree_digest(self):
        digest = hashlib.sha256()
        for path in sorted(self.path.rglob("*")):
            digest.update(str(path.relative_to(self.path)).encode())
            if path.is_file():
                digest.update(path.read_bytes())
        return digest.hexdigest()


def fid(repo, raw):
    return ledger.coordinator_finding_id(repo, raw)


class JsonInputTests(unittest.TestCase):
    def setUp(self):
        self.root = Root()
        self.addCleanup(self.root.cleanup)
        self.root.put("valid", "001", "app--good", receipt(findings=[finding("valid")]))
        self.root.coordinator("valid", {})

    def assert_bad_input_is_counted(self, text, *, coordinator=False):
        if coordinator:
            self.root.coordinator("broken", {})
            path = self.root.path / "broken" / "coordinator" / "state.json"
            path.write_text(text, encoding="utf-8")
            count = "unreadable_states"
        else:
            self.root.put("broken", "001", "app--bad", text)
            path = self.root.path / "broken/state/waves/001/run/app--bad/result.json"
            count = "unreadable_receipts"
        before = self.root.tree_digest()
        records, summary = ledger.extract(self.root.path, OBSERVED)
        self.assertEqual(summary["counts"][count], 1)
        self.assertEqual(summary["counts"]["jobs"], 1)
        self.assertEqual(summary["counts"]["findings"], 1)
        self.assertEqual(summary["counts"]["coordinated_lanes"], 1)
        self.assertEqual(summary["problems"][0]["path"], str(path))
        valid_path = self.root.path / "valid/state/waves/001/run/app--good/result.json"
        provenance = records["valid/001/app--good"]["provenance"]
        self.assertEqual(
            provenance["source_sha256"],
            hashlib.sha256(valid_path.read_bytes()).hexdigest(),
        )
        self.assertEqual(before, self.root.tree_digest())
        path.unlink()

    def test_deep_receipt_is_counted_and_valid_receipts_continue(self):
        text = '{"nested":' + "[" * 50000 + "0" + "]" * 50000 + "}"
        self.assert_bad_input_is_counted(text)

    def test_deep_coordinator_state_is_counted_and_valid_receipts_continue(self):
        text = '{"items":{},"nested":' + "[" * 50000 + "0" + "]" * 50000 + "}"
        self.assert_bad_input_is_counted(text, coordinator=True)

    def test_duplicate_keys_are_counted_in_receipts_and_coordinator_state(self):
        for text in (
            '{"items":{},"items":{}}',
            '{"items":{},"extra":{"key":1,"key":2}}',
        ):
            for coordinator in (False, True):
                with self.subTest(text=text, coordinator=coordinator):
                    self.assert_bad_input_is_counted(text, coordinator=coordinator)

    def test_nonfinite_numbers_are_counted_in_receipts_and_coordinator_state(self):
        for number in ("NaN", "Infinity", "-Infinity", "1e400", "-1e400"):
            text = '{"items":{},"extra":' + number + "}"
            for coordinator in (False, True):
                with self.subTest(number=number, coordinator=coordinator):
                    self.assert_bad_input_is_counted(text, coordinator=coordinator)

    def test_finite_json_preserves_values_and_digest_of_original_bytes(self):
        path = self.root.path / "finite.json"
        raw = b'{ "large": 1e308, "small": -1e-308, "nested": {"value": 1.25} }\n'
        path.write_bytes(raw)
        data, digest = ledger._read_json(path)
        self.assertEqual(
            data, {"large": 1e308, "small": -1e-308, "nested": {"value": 1.25}}
        )
        self.assertEqual(digest, hashlib.sha256(raw).hexdigest())


class LedgerInputTests(unittest.TestCase):
    BAD_LINES = (
        '{"type":"finding","id":"one","value":NaN}',
        '{"type":"finding","id":"one","value":Infinity}',
        '{"type":"finding","id":"one","value":1e400}',
        '{"type":"finding","id":"old","id":"new"}',
        '{"type":"finding","id":"one","value":{"x":1,"x":2}}',
    )

    def test_strict_ledger_errors_include_line_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            for line in self.BAD_LINES:
                with self.subTest(line=line):
                    path.write_text("\n" + line + "\n", encoding="utf-8")
                    with self.assertRaises(ledger.LedgerError) as caught:
                        ledger.load_ledger(path)
                    self.assertIn(f"{path}:2:", str(caught.exception))

    def test_prior_and_metrics_cli_refuse_invalid_ledger(self):
        root = Root()
        self.addCleanup(root.cleanup)
        path = root.path.parent / "ledger.jsonl"
        target = root.path.parent / "output.jsonl"
        commands = (
            ["metrics", "--ledger", str(path)],
            [
                "extract",
                "--runs-root",
                str(root.path),
                "--prior",
                str(path),
                "--out",
                str(target),
            ],
        )
        for line in self.BAD_LINES:
            path.write_text("\n" + line + "\n", encoding="utf-8")
            for command in commands:
                with self.subTest(line=line, command=command[0]):
                    out, err = io.StringIO(), io.StringIO()
                    with redirect_stdout(out), redirect_stderr(err):
                        code = ledger.main(command)
                    self.assertEqual(code, 2)
                    self.assertIn(f"{path}:2:", json.loads(err.getvalue())["error"])
                    self.assertEqual(out.getvalue(), "")
                    self.assertFalse(target.exists())

    def test_valid_ledger_preserves_finite_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            record = {
                "type": "finding",
                "id": "one",
                "value": {"large": 1e308, "small": -1e-308, "integer": 10**100},
            }
            path.write_text("\n" + json.dumps(record) + "\n", encoding="utf-8")
            self.assertEqual(ledger.load_ledger(path), {"one": record})


class IdentityTests(unittest.TestCase):
    def test_coordinator_id_matches_the_producer_contract(self):
        # Measured against a live claude-config coordinator item on 2026-09-27.
        claim = (
            "Stale planned brief jobs are never pruned, so every brief edit permanently "
            "orphans a row and brief_jobs grows without bound"
        )
        self.assertEqual(
            ledger.coordinator_finding_id(
                "action-stack", {"file": "server/briefs/store.ts", "claim": claim}
            ),
            "f-a01c6c7c09",
        )

    def test_fingerprint_normalises_path_case_separators_and_line_bucket(self):
        one = ledger.fingerprint("r", "bug-hunt", "Src\\A.py", 41, "The Cache, leaks!")
        two = ledger.fingerprint("r", "bug-hunt", "./src/a.py", 79, "the cache leaks")
        self.assertEqual(one, two)
        self.assertNotEqual(
            one, ledger.fingerprint("r", "bug-hunt", "src/a.py", 80, "the cache leaks")
        )
        self.assertNotEqual(
            one, ledger.fingerprint("r", "test-gaps", "src/a.py", 41, "the cache leaks")
        )

    def test_fingerprint_matches_the_coordinator_vectors(self):
        # Computed with claude-config tools/muse_coordinator.py fingerprint() at
        # 08ada37 (issue #387): a 40-line bucket, int() coercion, "-" when the
        # line is not a number. If the producer changes, these fail first.
        vectors = [
            (("r", "bug-hunt", "Src\\A.py", 41, "The Cache, leaks!"), "584c86f167d4"),
            (("r", "bug-hunt", "src/a.py", 80, "the cache leaks"), "1f1a523f0c21"),
            (
                (
                    "action-stack",
                    "test-gaps",
                    "server/briefs/store.ts",
                    None,
                    "No test covers the expiry path when the clock skews backwards "
                    "by more than a minute",
                ),
                "530d0a05e8b6",
            ),
            (("r", "", "a.py", "12", "x"), "f65bb6684865"),
            (("r", "review-range", "a.py", True, "y"), "03c8ca8f26db"),
            (("r", "review-range", "a.py", "abc", "y"), "ae4ed7c51024"),
        ]
        for args, expected in vectors:
            with self.subTest(args=args):
                self.assertEqual(ledger.fingerprint(*args), expected)

    def test_split_ignores_recipe_so_one_defect_never_straddles(self):
        a = ledger.cluster_key("r", "src/a.py", 3, "same defect")
        self.assertEqual(
            ledger.split_for(a),
            ledger.split_for(ledger.cluster_key("r", "SRC/a.py", 5, "Same defect")),
        )

    def test_holdout_share_is_near_the_declared_percentage(self):
        splits = [
            ledger.split_for(ledger.cluster_key("r", f"f{i}.py", i, f"claim {i}"))
            for i in range(4000)
        ]
        share = splits.count("holdout") / len(splits)
        self.assertAlmostEqual(share, ledger.HOLDOUT_PERCENT / 100, delta=0.03)


class ExtractTests(unittest.TestCase):
    def setUp(self):
        self.root = Root()
        self.addCleanup(self.root.cleanup)
        self.real = finding("real defect in parser")
        self.fake = finding("imagined defect", file="src/b.py", line=99, severity="low")
        self.drift = finding("docs claim a flag that exists")
        self.root.put(
            "lane", "001", "app--st-bh1", receipt(findings=[self.real, self.fake])
        )
        self.root.put(
            "lane",
            "002",
            "app--st-dd",
            receipt(recipe="doc-drift", findings=[self.drift]),
        )
        self.root.put("lane", "003", "app--cw-0", receipt(recipe=None, mode="worker"))
        self.root.put(
            "lane",
            "004",
            "app--st-bh1",
            receipt(findings=[self.fake], started_at="2026-09-27T09:00:00+00:00"),
        )
        self.real_id, self.fake_id, self.drift_id = (
            fid("app", f) for f in (self.real, self.fake, self.drift)
        )
        items = {
            self.real_id: {
                "kind": "finding",
                "repo": "app",
                "status": "fixing",
                "class": "medium",
                "decided_by": "codex",
                "verified": False,
                "decided": "2026-09-26T12:00:00+00:00",
                "worker": "cw-0",
                "source": "wave 001 app--st-bh1",
            },
            self.fake_id: {
                "kind": "finding",
                "repo": "app",
                "status": "dropped",
                "class": "low",
                "decided_by": "codex",
                "verified": False,
                "decided": "2026-09-26T12:00:00+00:00",
                "reason": "not reachable",
                "source": "wave 001 app--st-bh1",
            },
            "w-1": {
                "kind": "worktree",
                "repo": "app",
                "status": "published",
                "finding": self.real_id,
                "entry": "cw-0",
                "pr_url": "https://github.com/o/app/pull/7",
                "verify": "passed",
            },
        }
        turns = [
            {
                "kind": "triage",
                "runtime": "codex",
                "status": "ok",
                "seconds": 30.0,
                "dir": "x/20260926T120000",
                "finished": "2026-09-26T12:00:00+00:00",
                "items": [self.real_id, self.fake_id, self.drift_id],
                "attempts": [
                    {"runtime": "codex", "ok": True, "fault": None, "timed_out": False}
                ],
                "outcome": {
                    "fix": [self.real_id],
                    "drop": [self.fake_id, self.drift_id],
                    "defer": [],
                },
            },
            {
                "kind": "publish",
                "runtime": "codex",
                "status": "failed",
                "seconds": 1800.0,
                "dir": "x/20260926T130000",
                "items": ["w-1"],
                "attempts": [
                    {
                        "runtime": "codex",
                        "ok": False,
                        "fault": "timeout",
                        "timed_out": True,
                    }
                ],
                "outcome": {"published": ["w-1"]},
            },
        ]
        self.root.coordinator("lane", items, turns)
        self.root.put(
            "free",
            "001",
            "lib--st-tg",
            receipt(recipe="test-gaps", findings=[finding("untested branch")]),
        )

    def run_extract(self, pr_states=None):
        return ledger.extract(self.root.path, OBSERVED, pr_states)

    def test_extract_joins_receipts_verdicts_workers_and_prs(self):
        records, summary = self.run_extract()
        real = records[f"lane/{self.real_id}"]
        self.assertEqual(real["verdict"], "confirmed")
        self.assertEqual(real["origin"]["recipe"], "bug-hunt")
        self.assertEqual(real["origin"]["base_sha"], BASE)
        self.assertEqual(real["judge"], "codex")
        self.assertEqual(real["pr_url"], "https://github.com/o/app/pull/7")
        self.assertEqual(real["publication"], "published")
        self.assertEqual(records[f"lane/{self.fake_id}"]["verdict"], "refuted")
        self.assertEqual(
            records[f"lane/{self.fake_id}"]["sightings"],
            ["lane/001/app--st-bh1", "lane/004/app--st-bh1"],
        )
        free = [
            r
            for r in records.values()
            if r["type"] == "finding" and r["lane"] == "free"
        ]
        self.assertEqual([r["verdict"] for r in free], ["unjudged"])
        self.assertEqual(summary["counts"]["jobs"], 5)
        self.assertEqual(summary["counts"]["coordinated_lanes"], 1)

    def test_pruned_items_recover_their_verdict_from_turn_outcomes(self):
        records, summary = self.run_extract()
        drift = records[f"lane/{self.drift_id}"]
        self.assertEqual(
            (drift["verdict"], drift["status_raw"], drift["judge"]),
            ("refuted", "pruned", "codex"),
        )
        self.assertEqual(summary["counts"]["verdicts_from_turns"], 1)

    def test_turn_records_carry_faults_and_timeouts(self):
        records, _ = self.run_extract()
        publish = records["lane/turn/20260926T130000"]
        self.assertEqual(
            (publish["status"], publish["timed_out"], publish["faults"]),
            ("failed", True, ["timeout"]),
        )

    def test_unknown_status_is_kept_not_guessed(self):
        state_path = self.root.path / "lane" / "coordinator" / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["items"][self.real_id]["status"] = "quarantined"
        state_path.write_text(json.dumps(state), encoding="utf-8")
        records, _ = self.run_extract()
        self.assertEqual(records[f"lane/{self.real_id}"]["verdict"], "unknown")
        self.assertEqual(records[f"lane/{self.real_id}"]["status_raw"], "quarantined")

    def test_unreadable_receipt_is_reported_not_fatal(self):
        self.root.put("lane", "005", "app--broken", "{not json")
        records, summary = self.run_extract()
        self.assertEqual(summary["counts"]["unreadable_receipts"], 1)
        self.assertTrue(summary["problems"][0]["path"].endswith("result.json"))
        self.assertIn(f"lane/{self.real_id}", records)

    def test_ledger_is_deterministic_and_the_runs_root_is_untouched(self):
        before = self.root.tree_digest()
        out_dir = Path(self.root._tmp.name) / "out"
        outputs = []
        for name in ("a.jsonl", "b.jsonl"):
            records, _ = self.run_extract()
            ledger.write_ledger(records, out_dir / name, self.root.path)
            outputs.append((out_dir / name).read_bytes())
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(before, self.root.tree_digest())

    def test_refuses_to_write_inside_the_runs_root(self):
        records, _ = self.run_extract()
        with self.assertRaises(ledger.LedgerError):
            ledger.write_ledger(
                records, self.root.path / "lane" / "ledger.jsonl", self.root.path
            )

    def test_prior_ledger_carries_pruned_records_and_marks_supersession(self):
        records, _ = self.run_extract()
        prior = {k: dict(v) for k, v in records.items()}
        prior["gone/f-0000000000"] = dict(
            records[f"lane/{self.real_id}"], id="gone/f-0000000000"
        )
        prior[f"lane/{self.fake_id}"]["verdict"] = "pending"
        merged, carried = ledger.merge_prior(records, prior)
        self.assertEqual(carried, 1)
        self.assertTrue(merged["gone/f-0000000000"]["carried"])
        self.assertIn("supersedes", merged[f"lane/{self.fake_id}"])
        self.assertNotIn("supersedes", merged[f"lane/{self.real_id}"])

    def test_a_carried_finding_is_rekeyed_under_the_current_rule(self):
        records, _ = self.run_extract()
        stale = dict(
            records[f"lane/{self.real_id}"],
            id="gone/f-0000000001",
            fingerprint="000000000000",
            cluster="000000000000",
            split="holdout",
        )
        del stale["key_rule"]  # a record keyed before the rule was named
        merged, carried = ledger.merge_prior(records, {stale["id"]: stale})
        self.assertEqual(carried, 1)
        carried_record = merged["gone/f-0000000001"]
        live = records[f"lane/{self.real_id}"]
        for field in ("fingerprint", "cluster", "split", "key_rule"):
            self.assertEqual(carried_record[field], live[field], field)
        self.assertEqual(carried_record["supersedes"], ledger._digest(stale))

    def test_a_current_rule_key_is_carried_unchanged(self):
        # The stored line is normalised; re-keying from it would move a finding
        # whose receipt carried a string line (Codex on #390).
        records, _ = self.run_extract()
        current = dict(
            records[f"lane/{self.real_id}"],
            id="gone/f-0000000002",
            line=None,
            fingerprint="keyed-from-raw",
        )
        merged, _ = ledger.merge_prior(records, {current["id"]: current})
        carried = merged["gone/f-0000000002"]
        self.assertEqual(carried["fingerprint"], "keyed-from-raw")
        self.assertNotIn("supersedes", carried)

    def test_pr_states_join_on_url(self):
        states = {
            "https://github.com/o/app/pull/7": {
                "state": "MERGED",
                "merged_at": "2026-09-01T00:00:00Z",
                "reverted": False,
            }
        }
        records, _ = self.run_extract(states)
        self.assertEqual(records[f"lane/{self.real_id}"]["pr"]["state"], "MERGED")

    def prune(self, fid):
        path = self.root.path / "lane" / "coordinator" / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["items"].pop(fid)
        path.write_text(json.dumps(state), encoding="utf-8")

    def test_a_pruned_item_keeps_its_prior_label_and_pr(self):
        states = {
            "https://github.com/o/app/pull/7": {
                "state": "MERGED",
                "merged_at": "2026-09-01T00:00:00Z",
                "reverted": False,
            }
        }
        prior, _ = self.run_extract(states)
        self.prune(self.real_id)
        # the fix turn survives: current has a weaker, turn-derived label
        current, _ = self.run_extract()
        merged, carried = ledger.merge_prior(current, prior)
        real = merged[f"lane/{self.real_id}"]
        self.assertEqual(carried, 0)
        self.assertEqual(real["verdict"], "confirmed")
        self.assertEqual(real["status_raw"], "fixing")
        self.assertEqual(real["class"], "medium")
        self.assertEqual(real["pr"]["state"], "MERGED")
        self.assertTrue(real["labels_carried"])
        # once the turn has aged out too, the receipt alone still keeps the label
        path = self.root.path / "lane" / "coordinator" / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["turns"] = []
        path.write_text(json.dumps(state), encoding="utf-8")
        current, _ = self.run_extract()
        self.assertEqual(current[f"lane/{self.real_id}"]["verdict"], "unjudged")
        merged, _ = ledger.merge_prior(current, prior)
        self.assertEqual(merged[f"lane/{self.real_id}"]["verdict"], "confirmed")
        self.assertTrue(merged[f"lane/{self.real_id}"]["coordinated"])

    def set_status(self, fid, status):
        path = self.root.path / "lane" / "coordinator" / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["items"][fid]["status"] = status
        path.write_text(json.dumps(state), encoding="utf-8")

    def test_a_stale_pending_label_never_overwrites_a_later_turn_verdict(self):
        self.set_status(self.fake_id, "classified")
        prior, _ = self.run_extract()
        self.assertEqual(prior[f"lane/{self.fake_id}"]["verdict"], "pending")
        self.prune(self.fake_id)  # the drop turn decided it, then the item aged out
        current, _ = self.run_extract()
        merged, _ = ledger.merge_prior(current, prior)
        fake = merged[f"lane/{self.fake_id}"]
        self.assertEqual((fake["verdict"], fake["status_raw"]), ("refuted", "pruned"))
        self.assertNotIn("labels_carried", fake)

    def test_a_live_item_is_never_overridden_by_a_prior_decision(self):
        prior, _ = self.run_extract()  # real is fixing
        self.set_status(self.real_id, "classified")  # its worker parked; re-triage
        current, _ = self.run_extract()
        merged, _ = ledger.merge_prior(current, prior)
        self.assertEqual(merged[f"lane/{self.real_id}"]["verdict"], "pending")

    def test_carried_pr_urls_join_fresh_pr_states(self):
        prior, _ = self.run_extract()
        self.prune(self.real_id)
        path = self.root.path / "lane" / "coordinator" / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["items"].pop("w-1")
        state["turns"] = []
        path.write_text(json.dumps(state), encoding="utf-8")
        states = {
            "https://github.com/o/app/pull/7": {
                "state": "MERGED",
                "merged_at": "2026-09-01T00:00:00Z",
            }
        }
        current, _ = self.run_extract(states)
        self.assertIsNone(current[f"lane/{self.real_id}"]["pr_url"])
        merged, _ = ledger.merge_prior(current, prior)
        ledger.join_pr_states(merged, states)
        real = merged[f"lane/{self.real_id}"]
        self.assertEqual(real["pr_url"], "https://github.com/o/app/pull/7")
        self.assertEqual(real["pr"]["state"], "MERGED")

    def test_a_fresher_item_label_still_wins_over_the_prior(self):
        prior, _ = self.run_extract()
        path = self.root.path / "lane" / "coordinator" / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["items"][self.real_id]["status"] = "dropped"
        path.write_text(json.dumps(state), encoding="utf-8")
        current, _ = self.run_extract()
        merged, _ = ledger.merge_prior(current, prior)
        self.assertEqual(merged[f"lane/{self.real_id}"]["verdict"], "refuted")
        self.assertNotIn("labels_carried", merged[f"lane/{self.real_id}"])
        self.assertIn("supersedes", merged[f"lane/{self.real_id}"])

    def test_turn_recovered_verdict_still_joins_the_worktree(self):
        self.prune(self.real_id)
        records, _ = self.run_extract()
        real = records[f"lane/{self.real_id}"]
        self.assertEqual((real["verdict"], real["status_raw"]), ("confirmed", "pruned"))
        self.assertEqual(real["pr_url"], "https://github.com/o/app/pull/7")

    def test_structurally_wrong_json_is_reported_not_fatal(self):
        self.root.put(
            "lane", "006", "app--odd", receipt(report={"findings": 5}, recipe=[1])
        )
        self.root.put("lane", "007", "app--odd2", receipt(worktree="nope"))
        records, summary = self.run_extract()
        # wrong-typed fields degrade to nulls and zero findings rather than aborting
        self.assertEqual(records["lane/006/app--odd"]["findings"], None)
        self.assertIsNone(records["lane/007/app--odd2"]["base_sha"])
        self.assertNotIn("unreadable_receipts", summary["counts"])
        path = self.root.path / "lane" / "coordinator" / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["turns"][0]["items"] = 3
        state["turns"][0]["outcome"]["fix"] = 7
        state["items"][self.fake_id]["reason"] = {"nested": True}
        state["items"]["w-2"] = {"kind": "worktree", "finding": ["unhashable"]}
        path.write_text(json.dumps(state), encoding="utf-8")
        records, summary = self.run_extract()
        self.assertNotIn("unreadable_states", summary["counts"])
        self.assertEqual(records[f"lane/{self.real_id}"]["verdict"], "confirmed")
        self.assertEqual(records["lane/turn/20260926T120000"]["items"], 0)

    def test_non_scalar_dimensions_degrade_to_null_and_metrics_still_run(self):
        self.root.put(
            "lane",
            "008",
            "app--odd3",
            receipt(recipe=["x"], effort={"a": 1}, runtime=[1]),
        )
        path = self.root.path / "lane" / "coordinator" / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["turns"][0]["kind"] = ["triage"]
        state["turns"][0]["runtime"] = {"r": 1}
        state["items"][self.fake_id]["decided_by"] = ["codex"]
        path.write_text(json.dumps(state), encoding="utf-8")
        records, _ = self.run_extract()
        odd = records["lane/008/app--odd3"]
        self.assertEqual(
            (odd["recipe"], odd["effort"], odd["runtime"]), (None, None, None)
        )
        self.assertIn("jobs", ledger.metrics(records, "all"))

    def test_a_repeated_finding_in_one_receipt_is_one_sighting(self):
        self.root.put(
            "lane", "009", "app--dup", receipt(findings=[self.real, self.real])
        )
        records, _ = self.run_extract()
        self.assertEqual(
            records[f"lane/{self.real_id}"]["sightings"],
            ["lane/001/app--st-bh1", "lane/009/app--dup"],
        )

    def test_a_failing_overlay_rolls_back_to_receipt_only_findings(self):
        original = ledger._overlay

        def partial_then_fail(lane, cstate, lane_findings, records, *rest):
            original(lane, cstate, lane_findings, records, *rest)
            raise TypeError("injected after mutation")

        ledger._overlay = partial_then_fail
        self.addCleanup(setattr, ledger, "_overlay", original)
        records, summary = self.run_extract()
        self.assertEqual(summary["counts"]["unreadable_states"], 1)
        self.assertNotIn("coordinated_lanes", summary["counts"])
        self.assertNotIn("lane/turn/20260926T120000", records)
        # no half-applied label set survives the failure
        self.assertEqual(records[f"lane/{self.real_id}"]["verdict"], "unjudged")

    def test_turn_ids_use_the_last_path_component_on_any_platform(self):
        path = self.root.path / "lane" / "coordinator" / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["turns"][0]["dir"] = "C:\\runs\\lane\\coordinator\\turns\\20260926T120000"
        del state["turns"][1]["dir"]
        state["turns"][1]["started"] = "2026-09-26T13:00:00+00:00"
        path.write_text(json.dumps(state), encoding="utf-8")
        records, _ = self.run_extract()
        self.assertIn("lane/turn/20260926T120000", records)
        self.assertIn("lane/turn/2026-09-26T13:00:00+00:00-publish", records)


class MetricsTests(unittest.TestCase):
    AS_OF = dt.datetime(2026, 9, 27, tzinfo=dt.timezone.utc)

    def records(self, *findings):
        result = {}
        for index, changes in enumerate(findings):
            record = ledger._new_finding(
                "lane",
                "app",
                f"f-{index:010d}",
                finding(f"claim {index}", line=index * 100),
                None,
            )
            record.update({"coordinated": True, "split": "dev"})
            record.update(changes)
            result[record["id"]] = record
        return result

    def test_precision_counts_only_decided_verdicts(self):
        records = self.records(
            {"verdict": "confirmed"},
            {"verdict": "refuted"},
            {"verdict": "refuted"},
            {"verdict": "pending"},
        )
        block = ledger.metrics(records, "dev", self.AS_OF)["findings"]
        self.assertEqual(
            (block["confirmed"], block["refuted"], block["pending"]), (1, 2, 1)
        )
        self.assertEqual(block["precision"], 0.333)
        self.assertEqual(block["beta"], [2, 3])

    def test_dev_split_excludes_the_holdout(self):
        records = self.records(
            {"verdict": "confirmed"}, {"verdict": "refuted", "split": "holdout"}
        )
        dev = ledger.metrics(records, "dev", self.AS_OF)
        self.assertEqual(dev["findings"]["findings"], 1)
        self.assertEqual(dev["holdout_manifest"]["findings"], 1)
        self.assertEqual(
            ledger.metrics(records, "all", self.AS_OF)["findings"]["findings"], 2
        )

    def test_merge_maturation_and_reverts(self):
        old, new = "2026-09-10T00:00:00Z", "2026-09-25T00:00:00Z"

        late, early = "2026-09-26T00:00:00Z", "2026-09-11T00:00:00Z"

        def pr(merged_at, reverted, observed_at=late):
            return {
                "state": "MERGED",
                "merged_at": merged_at,
                "reverted": reverted,
                "observed_at": observed_at,
            }

        records = self.records(
            {"verdict": "confirmed", "pr_url": "u1", "pr": pr(old, False)},
            {"verdict": "confirmed", "pr_url": "u2", "pr": pr(old, None)},
            {"verdict": "confirmed", "pr_url": "u3", "pr": pr(old, True)},
            {"verdict": "confirmed", "pr_url": "u4", "pr": pr(new, False)},
            # checked one day after merging: a later revert would be invisible
            {"verdict": "confirmed", "pr_url": "u6", "pr": pr(old, False, early)},
            {"verdict": "confirmed", "pr_url": "u5", "publication": "rejected"},
            {"verdict": "confirmed"},
            {"verdict": "refuted"},
        )
        closure = ledger.metrics(records, "dev", self.AS_OF)["closure"]
        self.assertEqual(closure["merged"], 5)
        self.assertEqual(closure["merged_matured"], 1)
        self.assertEqual(closure["merged_maturing"], 1)
        self.assertEqual(closure["merged_revert_unchecked"], 2)
        self.assertEqual(closure["reverted"], 1)
        self.assertEqual(closure["rejected"], 1)
        self.assertEqual(closure["terminal"], 7)
        self.assertEqual(closure["closure_rate"], round(7 / 8, 3))

    def test_decided_fraction_excludes_pending_and_unjudged(self):
        records = self.records(
            {"verdict": "confirmed"},
            {"verdict": "pending"},
            {"verdict": "unjudged", "coordinated": False},
            {"verdict": "refuted"},
        )
        result = ledger.metrics(records, "dev", self.AS_OF)
        self.assertEqual(result["coordinated_fraction"], 0.75)
        self.assertEqual(result["decided_fraction"], 0.5)

    def test_refuted_rediscovery_after_the_verdict_is_counted(self):
        records = self.records(
            {
                "verdict": "refuted",
                "decided_at": "2026-09-26T12:00:00+00:00",
                "sightings": ["j/1", "j/2", "j/3"],
            }
        )
        for job_id, started in (
            ("j/1", "2026-09-26T10:00:00+00:00"),
            ("j/2", "2026-09-26T11:00:00+00:00"),
            ("j/3", "2026-09-27T01:00:00+00:00"),
        ):
            records[job_id] = {
                "type": "job",
                "id": job_id,
                "mode": "lens",
                "recipe": "bug-hunt",
                "runtime": "muse",
                "effort": "high",
                "status": "completed",
                "elapsed_seconds": 1.0,
                "findings": 1,
                "terminal_reason": None,
                "started_at": started,
            }
        rediscovery = ledger.metrics(records, "dev", self.AS_OF)["rediscovery"]
        self.assertEqual(rediscovery["refuted_rediscovered_after_verdict"], 1)
        self.assertEqual(rediscovery["repeat_sightings"], 2)

    def test_first_retained_sighting_after_the_verdict_counts(self):
        records = self.records(
            {
                "verdict": "refuted",
                "decided_at": "2026-09-26T12:00:00+00:00",
                "sightings": ["j/late"],
            }
        )
        records["j/late"] = {
            "type": "job", "id": "j/late", "mode": "lens", "recipe": "bug-hunt",
            "runtime": "muse", "effort": "high", "status": "completed",
            "elapsed_seconds": 1.0, "findings": 1, "terminal_reason": None,
            "started_at": "2026-09-27T01:00:00+00:00",
        }  # fmt: skip
        rediscovery = ledger.metrics(records, "dev", self.AS_OF)["rediscovery"]
        self.assertEqual(rediscovery["refuted_rediscovered_after_verdict"], 1)
        self.assertNotIn("repeat_sightings", rediscovery)


class FetchTests(unittest.TestCase):
    def test_revert_is_recognised_from_githubs_revert_body(self):
        calls = []

        def runner(path):
            calls.append(path)
            if path.startswith("repos/o/r/pulls/1"):
                return {"state": "closed", "merged_at": "2026-09-01T00:00:00Z"}
            if path.startswith("repos/o/r/pulls/2"):
                return {"state": "open", "merged_at": None}
            if path.startswith("search/issues"):
                return {"items": [{"html_url": "https://github.com/o/r/pull/9"}]}
            raise ValueError("unexpected " + path)

        prs = ledger.fetch_pr_states(
            [
                "https://github.com/o/r/pull/1",
                "https://github.com/o/r/pull/2",
                "not-a-url",
            ],
            runner,
            now=lambda: OBSERVED,
        )
        self.assertEqual(prs["https://github.com/o/r/pull/1"]["reverted"], True)
        self.assertEqual(prs["https://github.com/o/r/pull/1"]["observed_at"], OBSERVED)
        self.assertEqual(
            prs["https://github.com/o/r/pull/2"],
            {
                "state": "OPEN",
                "merged_at": None,
                "reverted": None,
                "revert_url": None,
                "observed_at": OBSERVED,
            },
        )
        self.assertIsNone(prs["not-a-url"]["state"])
        self.assertIn("in%3Abody", calls[1])
        self.assertIn("Reverts%20o%2Fr%231", calls[1])

    def test_non_object_responses_are_reported_not_fatal(self):
        prs = ledger.fetch_pr_states(
            ["https://github.com/o/r/pull/1"], lambda path: [], now=lambda: OBSERVED
        )
        self.assertIsNone(prs["https://github.com/o/r/pull/1"]["state"])

    def test_failed_probe_leaves_the_state_unknown(self):
        def runner(path):
            raise ValueError("HTTP 403")

        prs = ledger.fetch_pr_states(
            ["https://github.com/o/r/pull/1"], runner, now=lambda: OBSERVED
        )
        self.assertEqual(prs["https://github.com/o/r/pull/1"]["state"], None)
        self.assertIn("403", prs["https://github.com/o/r/pull/1"]["error"])


class CustodyTests(unittest.TestCase):
    """Issue #600: labels the swarm prunes are kept, and losing them is never silent."""

    def setUp(self):
        self.root = Root()
        self.addCleanup(self.root.cleanup)
        self.home = self.root.path.parent / "ledger"
        self.out = self.home / "ledger.jsonl"
        self.url = "https://github.com/o/app/pull/7"
        raw = finding("leaks a handle")
        self.id = f"lane/{fid('app', raw)}"
        self.root.put("lane", "001", "app--st-bh1", receipt(findings=[raw]))
        self.item = {"kind": "finding", "repo": "app", "status": "fixing"}
        self.items = {
            fid("app", raw): self.item,
            "w-1": {
                "kind": "worktree",
                "finding": fid("app", raw),
                "status": "published",
                "pr_url": self.url,
            },
        }
        self.root.coordinator("lane", self.items)

    def merged(self, urls):
        return {
            url: {
                "state": "MERGED",
                "merged_at": "2026-09-01T00:00:00+00:00",
                "reverted": False,
                "revert_url": None,
                "observed_at": OBSERVED,
            }
            for url in urls
        }

    def down(self, urls):
        return {url: {"state": None, "error": "offline"} for url in urls}

    def run_custody(self, floor=0.0, fetch=None):
        return ledger.custody(
            self.root.path, self.home, floor, OBSERVED, fetch or self.merged
        )

    def kinds(self, report):
        return [alert["kind"] for alert in report["alerts"]]

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ledger.main([str(arg) for arg in argv])
        return code, out.getvalue() + err.getvalue()

    def extract(self, *extra):
        return self.cli(
            "extract", "--runs-root", self.root.path, "--out", self.out, *extra
        )

    def test_a_pruned_label_survives_every_later_run(self):
        first = self.run_custody()
        self.assertEqual((first["first_run"], first["alerts"]), (True, []))
        self.root.coordinator("lane", {})  # the coordinator pruned the decided item
        second = self.run_custody()
        self.assertEqual((second["first_run"], second["alerts"]), (False, []))
        kept = ledger.load_ledger(self.out)[self.id]
        self.assertEqual(kept["verdict"], "confirmed")
        self.assertEqual(kept["pr"]["state"], "MERGED")

    def test_extract_without_the_ledger_it_replaces_is_refused(self):
        """The prior-loss drill: leaving --prior out is caught, and nothing is written."""
        self.run_custody()
        self.root.coordinator("lane", {})
        before = self.out.read_bytes()
        code, output = self.extract()
        self.assertEqual(code, 2, output)
        self.assertIn("1 labels", output)
        self.assertIn(self.id, output)
        self.assertEqual(self.out.read_bytes(), before)
        self.assertEqual(self.extract("--prior", self.out)[0], 0)
        self.assertEqual(self.extract("--allow-loss")[0], 0)
        self.assertIsNone(ledger.load_ledger(self.out)[self.id]["pr_url"])

    def test_a_whole_record_the_swarm_deleted_counts_as_a_loss(self):
        self.run_custody()
        existing = ledger.load_ledger(self.out)
        self.assertEqual(ledger.losses({}, existing), {"records": sorted(existing)})
        self.assertEqual(ledger.losses(existing, existing), {})

    def test_a_live_item_may_lower_its_own_label(self):
        self.run_custody()
        existing = ledger.load_ledger(self.out)
        reopened = dict(existing[self.id], status_raw="new", verdict="pending")
        self.assertEqual(
            ledger.losses(dict(existing, **{self.id: reopened}), existing), {}
        )

    def test_a_ledger_that_vanished_between_runs_is_an_alert(self):
        self.run_custody()
        self.out.unlink()
        self.assertEqual(self.kinds(self.run_custody()), ["prior_lost"])
        self.out.write_text("", encoding="utf-8")
        self.assertEqual(self.kinds(self.run_custody()), ["prior_lost"])

    def test_a_failed_probe_never_replaces_an_observed_pr_state(self):
        self.run_custody()
        report = self.run_custody(fetch=self.down)
        self.assertEqual(self.kinds(report), ["pr_probes_failed"])
        self.assertIn("1 of 1 PRs", report["alerts"][0]["detail"])
        self.assertEqual(ledger.load_ledger(self.out)[self.id]["pr"]["state"], "MERGED")
        # the same through the three separate commands
        states = self.home / "states.json"
        states.write_text(
            json.dumps(
                {"schema": ledger.PR_STATES_SCHEMA, "prs": self.down([self.url])}
            ),
            encoding="utf-8",
        )
        code, output = self.extract("--prior", self.out, "--pr-states", states)
        self.assertEqual(code, 0, output)
        self.assertEqual(ledger.load_ledger(self.out)[self.id]["pr"]["state"], "MERGED")

    def test_a_failed_probe_without_the_prior_ledger_is_a_loss_too(self):
        self.run_custody()
        states = self.home / "states.json"
        states.write_text(
            json.dumps(
                {"schema": ledger.PR_STATES_SCHEMA, "prs": self.down([self.url])}
            ),
            encoding="utf-8",
        )
        code, output = self.extract("--pr-states", states)  # the item is still live
        self.assertEqual(code, 2, output)
        self.assertIn("1 pr_fields", output)

    def test_half_answered_probes_keep_what_was_known_and_take_what_is_new(self):
        failed_search = {"state": "MERGED", "reverted": None, "error": "rate limit"}
        gone = {"state": None, "error": "offline"}
        opened = {"state": "OPEN", "reverted": None}
        settled = {"state": "MERGED", "reverted": False}
        for new, old, kept in (
            (gone, failed_search, True),  # the merge itself is still known
            (failed_search, opened, False),  # the merge is news
            (failed_search, settled, True),  # the revert check had an answer
            (gone, gone, False),
            (settled, failed_search, False),
            (gone, None, False),
        ):
            with self.subTest(new=new, old=old):
                self.assertEqual(ledger._says_less(new, old), kept)

    def test_a_new_pr_never_inherits_the_state_of_the_one_before(self):
        self.run_custody()
        second = "https://github.com/o/app/pull/8"
        self.items["w-1"]["pr_url"] = second
        self.root.coordinator("lane", self.items)
        report = self.run_custody(fetch=self.down)
        self.assertEqual(self.kinds(report), ["pr_probes_failed"])
        kept = ledger.load_ledger(self.out)[self.id]
        self.assertEqual(kept["pr_url"], second)
        self.assertIsNone(kept["pr"]["state"])

    def test_an_empty_runs_root_is_an_alert_and_not_a_lost_ledger_later(self):
        empty = self.root.path.parent / "moved"
        empty.mkdir()
        for _ in range(2):
            report = ledger.custody(empty, self.home, 0.0, OBSERVED, self.merged)
            self.assertEqual(self.kinds(report), ["no_receipts"])
        self.assertEqual(self.run_custody()["alerts"], [])
        before = ledger.load_ledger(self.out)
        report = ledger.custody(empty, self.home, 0.0, OBSERVED, self.merged)
        self.assertEqual(self.kinds(report), ["no_receipts"])
        self.assertEqual(set(ledger.load_ledger(self.out)), set(before))

    def test_a_run_cut_short_repeats_its_alert(self):
        self.run_custody()
        for name in ("write_ledger", "metrics"):
            with self.subTest(cut_at=name):
                self.out.unlink(missing_ok=True)
                with mock.patch.object(ledger, name, side_effect=OSError("disk")):
                    with self.assertRaises(OSError):
                        self.run_custody()
                self.assertEqual(self.kinds(self.run_custody()), ["prior_lost"])
        self.out.unlink()
        (self.home / "custody.json").write_text("{cut", encoding="utf-8")
        self.assertEqual(self.kinds(self.run_custody()), ["prior_lost"])

    def test_a_wrong_typed_pr_url_degrades_to_null(self):
        self.items["w-1"]["pr_url"] = [self.url]
        self.root.coordinator("lane", self.items)
        self.assertEqual(self.run_custody()["alerts"], [])
        self.assertIsNone(ledger.load_ledger(self.out)[self.id]["pr_url"])

    def test_the_ledger_is_never_kept_inside_the_runs_root(self):
        before = self.root.tree_digest()
        with self.assertRaisesRegex(ledger.LedgerError, "inside the runs root"):
            ledger.custody(
                self.root.path, self.root.path / "l", 0.0, OBSERVED, self.merged
            )
        self.assertEqual(self.root.tree_digest(), before)

    def test_the_floor_is_compared_before_rounding(self):
        block = {"findings": {"confirmed": 99, "refuted": 0, "findings": 2000}}
        with mock.patch.object(ledger, "metrics", return_value=block):
            report = self.run_custody(floor=0.05)
        self.assertEqual(self.kinds(report), ["decided_below_floor"])

    def test_each_condition_raises_its_own_alert(self):
        self.root.put("lane", "002", "app--st-bh2", "{not json")
        stray = dict(self.item, claim="nobody reported this", file="b.py", line=1)
        self.root.coordinator("lane", dict(self.items, **{"f-0000000000": stray}))
        report = self.run_custody()
        self.assertEqual(self.kinds(report), ["unjoined_items", "unreadable"])
        self.assertIn("1 coordinator items", report["alerts"][0]["detail"])
        self.assertIn("result.json", report["alerts"][1]["detail"])

    def test_the_decided_floor_is_compared_with_the_open_split(self):
        for n in range(30):  # undecided findings in a lane nobody triages
            self.root.put(
                "idle",
                f"{n:03}",
                "app--st-bh1",
                receipt(findings=[finding(f"claim number {n}", file=f"src/{n}.py")]),
            )
        report = self.run_custody(floor=0.5)
        self.assertEqual(self.kinds(report), ["decided_below_floor"])
        self.assertLess(report["decided_fraction"], 0.5)
        self.assertEqual(self.run_custody(floor=0.0)["alerts"], [])

    def test_the_command_exits_three_on_an_alert_and_leaves_its_report(self):
        self.run_custody()
        self.out.unlink()
        with mock.patch.object(ledger, "fetch_pr_states", self.merged):
            args = ("--runs-root", self.root.path, "--dir", self.home)
            code, output = self.cli("custody", *args, "--decided-floor", "0")
            self.assertEqual(code, 3, output)
            self.assertEqual(
                json.loads((self.home / "custody.json").read_text("utf-8")),
                json.loads(output),
            )
            self.assertEqual(self.cli("custody", *args, "--decided-floor", "0")[0], 0)
            self.assertEqual(self.cli("custody", *args, "--decided-floor", "2")[0], 2)


class CliTests(unittest.TestCase):
    def test_holdout_is_sealed_without_a_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "l.jsonl"
            path.write_text("", encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                code = ledger.main(
                    ["metrics", "--ledger", str(path), "--split", "holdout"]
                )
            self.assertEqual(code, 2)
            self.assertIn("sealed", err.getvalue())
            out = io.StringIO()
            with redirect_stdout(out):
                code = ledger.main(
                    [
                        "metrics",
                        "--ledger",
                        str(path),
                        "--split",
                        "holdout",
                        "--unseal",
                        "final eval",
                    ]
                )
            self.assertEqual(code, 0)
            self.assertEqual(
                json.loads(out.getvalue())["unsealed_because"], "final eval"
            )

    def test_extract_cli_writes_outside_and_refuses_inside(self):
        root = Root()
        self.addCleanup(root.cleanup)
        root.put("lane", "001", "app--st-bh1", receipt(findings=[finding("x")]))
        out = io.StringIO()
        with redirect_stdout(out):
            code = ledger.main(
                [
                    "extract",
                    "--runs-root",
                    str(root.path),
                    "--out",
                    str(root.path.parent / "l.jsonl"),
                    "--observed-at",
                    OBSERVED,
                ]
            )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["records"], 2)
        with redirect_stderr(io.StringIO()):
            code = ledger.main(
                [
                    "extract",
                    "--runs-root",
                    str(root.path),
                    "--out",
                    str(root.path / "l.jsonl"),
                ]
            )
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
