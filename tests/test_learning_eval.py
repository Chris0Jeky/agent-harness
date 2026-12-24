"""Replay evaluator: hold-out selection, oracles, paired comparison and gates.

Runs the synthetic memory-eval suite in schemas/learning/examples/memory-eval;
no live ledger is read.
"""

import copy
import importlib.util
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "learning_eval", ROOT / "scripts" / "learning_eval.py"
)
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)
lc = ev.contracts

SUITE = ROOT / "schemas" / "learning" / "examples" / "memory-eval"
AT = "2026-09-05T00:00:00Z"
# The example suite's split salt: a synthetic beacon fixed after its candidate (09-03).
SALT_DRAW = {"source": "agent-hq@" + "7" * 40, "at": "2026-09-04T00:00:00Z"}
JUDGE = {"kind": "llm_judge", "runtime": "grok", "model": "m", "session": "judge-1"}


def load():
    return {
        "cases": lc.read_records(SUITE / "cases.jsonl"),
        "baseline": lc.read_records(SUITE / "baseline-outputs.json")[0],
        "candidate_outputs": lc.read_records(SUITE / "candidate-outputs.json")[0],
        "candidate": lc.read_records(SUITE / "candidate.json")[0],
        "experiences": lc.read_records(SUITE / "experiences.jsonl"),
        "salt_draw": dict(SALT_DRAW),
    }


def run(inputs=None, **options):
    inputs = inputs or load()
    options.setdefault("at", AT)
    options.setdefault("gate", "retrieval_regression")
    options.setdefault("salt_draw", inputs.get("salt_draw"))
    return ev.evaluate(
        inputs["cases"],
        inputs["baseline"],
        inputs["candidate_outputs"],
        inputs["candidate"],
        inputs["experiences"],
        **options,
    )


def labels(variant, verdicts, evaluator=JUDGE):
    return {
        "schema": "eval-labels/v1",
        "at": AT,
        "suite": "memory-eval-example",
        "variant": variant,
        "evaluator": evaluator,
        "labels": verdicts,
    }


class EvaluationEvidenceSafetyTests(unittest.TestCase):
    def test_candidate_retrieval_failures_stay_in_the_denominator(self):
        expected = run()["results"]["retrieval"]["n"]
        for output in (None, {"error": "synthetic failure"}, {"text": "no items"}):
            with self.subTest(output=output):
                inputs = load()
                case = next(
                    c for c in inputs["cases"] if c["oracle"]["kind"] == "ranked_recall"
                )
                outputs = inputs["candidate_outputs"]["outputs"]
                if output is None:
                    outputs.pop(case["id"])
                else:
                    outputs[case["id"]] = output
                retrieval = run(inputs)["results"]["retrieval"]
                self.assertEqual(retrieval["n"], expected)
                self.assertAlmostEqual(
                    retrieval["candidate"]["mrr"], (expected - 1) / expected
                )
                self.assertAlmostEqual(
                    retrieval["candidate"]["recall_at_k"], (expected - 1) / expected
                )

    def test_all_failed_retrievals_still_report_both_arms(self):
        inputs = load()
        expected = run()["results"]["retrieval"]["n"]
        for case in inputs["cases"]:
            if case["oracle"]["kind"] == "ranked_recall":
                for variant in ("baseline", "candidate_outputs"):
                    inputs[variant]["outputs"].pop(case["id"], None)
        retrieval = run(inputs)["results"]["retrieval"]
        self.assertIsNotNone(retrieval)
        self.assertEqual(retrieval["n"], expected)
        for variant in ("baseline", "candidate"):
            self.assertEqual(retrieval[variant], {"recall_at_k": 0.0, "mrr": 0.0})

    def test_retrieval_gate_cannot_hide_rank_or_recall_regressions(self):
        for rank_only in (False, True):
            with self.subTest(rank_only=rank_only):
                inputs = load()
                for case in inputs["cases"]:
                    if case["oracle"]["kind"] == "ranked_recall":
                        items = case["oracle"]["expected_items"]
                        inputs["baseline"]["outputs"][case["id"]] = {"items": items}
                        inputs["candidate_outputs"]["outputs"][case["id"]] = {
                            "items": ["irrelevant", *items] if rank_only else []
                        }
                # Other case wins are still statistically sufficient, but cannot
                # license a regression in the gate's named retrieval metrics.
                self.assertEqual(run(inputs, gate="offline_eval")["verdict"], "pass")
                report = run(inputs)
                self.assertEqual(report["verdict"], "fail")
                self.assertEqual(report["gate"]["result"], "fail")
                self.assertIn("retrieval", report["gate"]["summary"])
                self.assertEqual(lc.validate_record(report), [])

    def test_different_oracles_cannot_turn_one_input_into_independent_wins(self):
        inputs = load()
        base = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        inputs["cases"] = [
            dict(
                copy.deepcopy(base),
                id=f"case_tie-{n:06d}",
                input_ref=f"synthetic:independent/{n}",
            )
            for n in range(19)
        ] + [
            dict(
                copy.deepcopy(base),
                id=f"case_win-{n:06d}",
                input_ref="synthetic:one-dependent-input",
                oracle={"kind": "contains_all", "needles": [f"needle-{n}"]},
            )
            for n in range(5)
        ]
        for variant in ("baseline", "candidate_outputs"):
            inputs[variant]["outputs"] = {
                case["id"]: {"text": "main"} for case in inputs["cases"]
            }
        for case in inputs["cases"][19:]:
            inputs["candidate_outputs"]["outputs"][case["id"]] = {
                "text": "needle-0 needle-1 needle-2 needle-3 needle-4"
            }
        with self.assertRaisesRegex(ev.EvalRefusal, "dependent.*input|input.*oracle"):
            run(inputs)

    def test_evaluator_revision_changes_derived_report_identity(self):
        first = run()
        with mock.patch.object(ev, "TOOL", "synthetic-evaluator:next-revision"):
            second = run()
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["holdout_digest"], second["holdout_digest"])

    def test_catastrophic_regex_is_bounded_by_an_outer_watchdog(self):
        # The old code blocks in re.search. The test's own watchdog prevents that
        # regression from wedging the suite; the repaired worker refuses sooner.
        program = """
import importlib.util, sys
spec = importlib.util.spec_from_file_location('learning_eval', sys.argv[1])
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)
try:
    ev.grade({'id': 'case_bounded', 'oracle': {'kind': 'regex', 'pattern': '(a+)+$'}},
             {'text': 'a' * 40 + '!'})
except ev.EvalRefusal as exc:
    print(str(exc))
else:
    raise SystemExit('regex did not refuse')
"""
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-c",
                    program,
                    str(ROOT / "scripts/learning_eval.py"),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except subprocess.TimeoutExpired:
            self.fail("regex evaluation exceeded the independent 10-second watchdog")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("regex", result.stdout)
        self.assertIn("timeout", result.stdout)

    def test_regex_runner_failure_cannot_be_a_passing_grade(self):
        with mock.patch(
            "subprocess.Popen", side_effect=OSError("synthetic launch failure")
        ):
            with self.assertRaisesRegex(ev.EvalRefusal, "regex"):
                ev.grade(
                    {"id": "case_launch", "oracle": {"kind": "regex", "pattern": "x"}},
                    {"text": "x"},
                )

    def test_regex_worker_protocol_failures_refuse_instead_of_grading(self):
        for code, output in (
            (1, '{"matched": true}'),
            (0, "not json"),
            (0, "[]"),
            (0, '{"matched": 1}'),
            (0, '{"matched": true, "extra": 1}'),
            (0, '{"error": "synthetic worker failure"}'),
        ):
            completed = subprocess.CompletedProcess(
                [], code, stdout=output.encode("utf-8"), stderr=b""
            )
            with (
                self.subTest(code=code, output=output),
                mock.patch.object(ev, "_run_regex_worker", return_value=completed),
            ):
                with self.assertRaises(ev.EvalRefusal):
                    ev.grade(
                        {
                            "id": "case_protocol",
                            "oracle": {"kind": "regex", "pattern": "x"},
                        },
                        {"text": "x"},
                    )

    def test_regex_worker_preserves_false_grades(self):
        passed, detail = ev.grade(
            {"id": "case_no_match", "oracle": {"kind": "regex", "pattern": "^x$"}},
            {"text": "y"},
        )
        self.assertFalse(passed)
        self.assertEqual(detail, {})


class RegexExecutionContractTests(unittest.TestCase):
    def test_worker_reply_and_diagnostics_have_independent_capture_quotas(self):
        for descriptor, budget in (
            (1, "REGEX_REPLY_LIMIT_BYTES"),
            (2, "REGEX_STDERR_LIMIT_BYTES"),
        ):
            worker = (
                f"import os; os.write({descriptor}, b' ' * 128); "
                "os.write(1, b'{\"matched\": true}')"
            )
            with (
                self.subTest(descriptor=descriptor),
                mock.patch.object(ev, "_REGEX_WORKER", worker),
                mock.patch.object(ev, budget, 64, create=True),
            ):
                with self.assertRaisesRegex(ev.EvalRefusal, "capture quota"):
                    ev._bounded_regex("x", "x")

    def test_worker_overflow_kills_and_reaps_a_continuous_writer(self):
        worker = (
            "import os, time\nwhile True:\n"
            "    os.write(2, b'x' * 4096)\n    time.sleep(0.005)\n"
        )
        processes = []
        popen = subprocess.Popen

        def track_process(*args, **kwargs):
            process = popen(*args, **kwargs)
            processes.append(process)
            return process

        with (
            mock.patch.object(ev, "_REGEX_WORKER", worker),
            mock.patch.object(ev, "REGEX_STDERR_LIMIT_BYTES", 64, create=True),
            mock.patch.object(subprocess, "Popen", side_effect=track_process),
        ):
            with self.assertRaisesRegex(ev.EvalRefusal, "capture quota"):
                ev._bounded_regex("x", "x")
        self.assertEqual(1, len(processes))
        self.assertIsNotNone(processes[0].returncode, "worker was not reaped")

    def test_exact_reply_quota_remains_a_valid_grade(self):
        reply = b" " * 47 + b'{"matched": true}'
        self.assertEqual(64, len(reply))
        with (
            mock.patch.object(
                ev, "_REGEX_WORKER", f"import os; os.write(1, {reply!r})"
            ),
            mock.patch.object(ev, "REGEX_REPLY_LIMIT_BYTES", 64, create=True),
        ):
            self.assertTrue(ev._bounded_regex("x", "x"))

    def test_malformed_utf8_and_duplicate_members_refuse(self):
        for reply in (
            b'{"matched": false, "matched": true}',
            b'{"matched": true}\xff',
            b'{"matched": true}\n{"matched": false}',
        ):
            with (
                self.subTest(reply=reply),
                mock.patch.object(
                    ev, "_REGEX_WORKER", f"import os; os.write(1, {reply!r})"
                ),
            ):
                with self.assertRaisesRegex(
                    ev.EvalRefusal, "invalid regex worker response"
                ):
                    ev._bounded_regex("x", "x")

    def test_worker_and_execution_budgets_bind_identity_without_changing_metrics(self):
        first = run()
        changes = (
            ("_REGEX_WORKER", ev._REGEX_WORKER + "\n# equivalent worker revision\n"),
            ("REGEX_TIMEOUT_SECONDS", 3.0),
            ("REGEX_REPLY_LIMIT_BYTES", 8192),
            ("REGEX_STDERR_LIMIT_BYTES", 8192),
            ("REGEX_CLEANUP_GRACE_SECONDS", 2.0),
        )
        for name, value in changes:
            with self.subTest(contract=name):
                with mock.patch.object(ev, name, value, create=True):
                    changed = run()
                self.assertNotEqual(first["id"], changed["id"])
                self.assertEqual(first["holdout_digest"], changed["holdout_digest"])
                self.assertEqual(first["results"], changed["results"])


class ReviewEvidenceBindingTests(unittest.TestCase):
    def test_changed_selected_oracle_changes_identity_not_holdout_membership(self):
        inputs = load()
        case = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        inputs["baseline"]["outputs"][case["id"]] = {"text": "alpha"}
        inputs["candidate_outputs"]["outputs"][case["id"]] = {"text": "beta"}
        case["oracle"] = {"kind": "contains_all", "needles": ["beta"]}
        first = run(inputs)
        case["oracle"]["needles"] = ["alpha"]
        second = run(inputs)
        self.assertNotEqual(first["results"]["wins"], second["results"]["wins"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["holdout_digest"], second["holdout_digest"])

    def test_selected_input_and_category_are_bound_to_report_identity(self):
        original = run()
        for key, value in (
            ("input_ref", "synthetic:replacement-input"),
            ("category", "dynamic_state_tracking"),
        ):
            with self.subTest(field=key):
                inputs = load()
                case = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
                case[key] = value
                revised = run(inputs)
                self.assertNotEqual(original["id"], revised["id"])
                self.assertEqual(original["holdout_digest"], revised["holdout_digest"])

    def test_output_roles_cannot_be_swapped_under_the_same_report_identity(self):
        inputs = load()
        first = run(inputs)
        a, b = inputs["baseline"], inputs["candidate_outputs"]
        a["outputs"], b["outputs"] = b["outputs"], a["outputs"]
        second = run(inputs)
        self.assertNotEqual(first["results"]["wins"], second["results"]["wins"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["holdout_digest"], second["holdout_digest"])

    def test_case_order_and_recursive_json_key_order_do_not_change_identity(self):
        def reordered(value):
            if isinstance(value, dict):
                return {key: reordered(value[key]) for key in reversed(value)}
            if isinstance(value, list):
                return [reordered(item) for item in value]
            return value

        first = run()
        inputs = reordered(load())
        inputs["cases"].reverse()
        second = run(inputs)
        self.assertEqual(first, second)

    def clone_inputs(self):
        inputs = load()
        base = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        inputs["cases"] = [
            dict(copy.deepcopy(base), id=f"case_clone-{i}") for i in range(2)
        ]
        for variant in ("baseline", "candidate_outputs"):
            inputs[variant]["outputs"] = {
                c["id"]: {"text": "main"} for c in inputs["cases"]
            }
        return inputs

    def test_conflicting_clone_outputs_in_either_arm_refuse(self):
        for variant in ("baseline", "candidate_outputs"):
            for missing in (False, True):
                with self.subTest(variant=variant, missing=missing):
                    inputs = self.clone_inputs()
                    outputs = inputs[variant]["outputs"]
                    if missing:
                        outputs.pop("case_clone-1")
                    else:
                        outputs["case_clone-1"] = {"text": "contradiction"}
                    with self.assertRaisesRegex(
                        ev.EvalRefusal, "conflicting.*evidence"
                    ):
                        run(inputs)

    def test_contradictory_trials_refuse_regardless_of_favourable_id_order(self):
        for wins_first in (False, True):
            with self.subTest(wins_first=wins_first):
                inputs = load()
                base = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
                cases = [
                    dict(
                        copy.deepcopy(base),
                        id=f"case_tie-{i}",
                        input_ref=f"s:tie/{i}",
                    )
                    for i in range(14)
                ]
                for i in range(6):
                    cases.extend(
                        dict(
                            copy.deepcopy(base), id=f"case_{i}-{j}", input_ref=f"s:{i}"
                        )
                        for j in range(2)
                    )
                inputs["cases"] = cases
                for variant in ("baseline", "candidate_outputs"):
                    inputs[variant]["outputs"] = {
                        c["id"]: {"text": "main"} for c in cases
                    }
                for i in range(6):
                    for j in range(2):
                        arm = (
                            "baseline"
                            if (j == 0) == wins_first
                            else "candidate_outputs"
                        )
                        inputs[arm]["outputs"][f"case_{i}-{j}"] = {"text": "master"}
                with self.assertRaisesRegex(ev.EvalRefusal, "conflicting.*evidence"):
                    run(inputs)

    def test_conflicting_clone_labels_in_either_arm_refuse(self):
        for variant in ("baseline", "candidate"):
            with self.subTest(variant=variant):
                inputs = self.clone_inputs()
                for case in inputs["cases"]:
                    case["oracle"] = {"kind": "judge"}
                labelled = [
                    labels(arm, {c["id"]: "pass" for c in inputs["cases"]})
                    for arm in ("baseline", "candidate")
                ]
                next(lab for lab in labelled if lab["variant"] == variant)["labels"][
                    "case_clone-1"
                ] = "fail"
                with self.assertRaisesRegex(ev.EvalRefusal, "conflicting.*evidence"):
                    run(inputs, labels=labelled)

    def test_identical_judge_clones_still_count_once(self):
        inputs = self.clone_inputs()
        for case in inputs["cases"]:
            case["oracle"] = {"kind": "judge"}
        labelled = [
            labels(arm, {c["id"]: "pass" for c in inputs["cases"]})
            for arm in ("baseline", "candidate")
        ]
        report = run(inputs, labels=labelled)
        self.assertEqual(report["cases"]["distinct_inputs"], 1)
        self.assertEqual(report["cases"]["clones"], 1)
        self.assertEqual(report["verdict"], "insufficient")


class RetrievalCoverageTests(unittest.TestCase):
    def winning_suite(self, ranked):
        inputs = load()
        original = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        inputs["cases"] = []
        inputs["baseline"]["outputs"] = {}
        inputs["candidate_outputs"]["outputs"] = {}
        for index in range(20):
            case = dict(
                copy.deepcopy(original),
                id=f"case_coverage-{index:06d}",
                input_ref=f"synthetic:coverage/{index}",
            )
            if index < ranked:
                case["oracle"] = {
                    "kind": "ranked_recall",
                    "expected_items": ["match"],
                    "k": 1,
                }
                baseline, candidate = {"items": []}, {"items": ["match"]}
            else:
                baseline, candidate = {"text": "master"}, {"text": "main"}
            inputs["cases"].append(case)
            inputs["baseline"]["outputs"][case["id"]] = baseline
            inputs["candidate_outputs"]["outputs"][case["id"]] = candidate
        return inputs

    def test_no_retrieval_measurements_cannot_certify_retrieval(self):
        inputs = self.winning_suite(0)
        report = run(inputs)
        self.assertEqual(report["results"]["wins"], 20)
        self.assertIsNone(report["results"]["retrieval"])
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))
        self.assertEqual(lc.validate_record(report), [])
        self.assertEqual(run(inputs, gate="offline_eval")["verdict"], "pass")

    def test_mixed_suite_retains_declared_overall_case_policy(self):
        # This remains an overall paired gate plus measured non-regression, not
        # a claim of retrieval-only statistical power (that policy is #513).
        report = run(self.winning_suite(1))
        self.assertEqual(report["cases"]["distinct_inputs"], 20)
        self.assertEqual(report["results"]["retrieval"]["n"], 1)
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(lc.validate_record(report), [])

    def test_all_retrieval_suite_can_certify_measured_improvement(self):
        report = run(self.winning_suite(20))
        self.assertEqual(report["results"]["retrieval"]["n"], 20)
        self.assertEqual(report["gate"]["result"], "pass")
        self.assertEqual(lc.validate_record(report), [])


class SuiteTests(unittest.TestCase):
    def test_example_suite_covers_every_memory_cell(self):
        cells = {(c["category"], c["layer"]) for c in load()["cases"]}
        for category in (
            "static_state_recall",
            "dynamic_state_tracking",
            "workflow_knowledge",
            "environment_gotchas",
            "false_premise",
        ):
            for layer in ("extraction", "retrieval", "behavioural"):
                self.assertIn((category, layer), cells)

    def test_candidate_beats_baseline_on_the_holdout(self):
        report = run()
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["tier"], "oracle")
        results = report["results"]
        self.assertEqual((results["wins"], results["losses"]), (20, 0))
        self.assertLess(results["sign_test_p"], 0.001)
        self.assertEqual(results["retrieval"]["candidate"]["mrr"], 1.0)
        self.assertEqual(
            set(results["by_layer"]), {"extraction", "retrieval", "behavioural"}
        )
        self.assertEqual(lc.validate_record(report), [])

    def test_training_evidence_and_its_cluster_are_excluded(self):
        report = run()
        counts = report["cases"]
        self.assertEqual(
            (counts["excluded_training"], counts["excluded_cluster"]), (1, 1)
        )
        evidence = set(load()["candidate"]["evidence"])
        self.assertFalse(evidence & set(report["anchors"]))
        evaluated = {r for r in report["results"]["by_category"]}
        self.assertTrue(evaluated)

    def test_the_gate_drops_into_a_promotion_record(self):
        report = run()
        gate = report["gate"]
        self.assertEqual(gate["holdout_digest"], report["holdout_digest"])
        record = {
            "schema": "promotion-record/v1",
            "id": "prom_eval-0001",
            "at": "2026-09-05T00:01:00Z",
            "producer": {
                "lane": "steward",
                "runtime": "tool",
                "model": None,
                "session": "s",
            },
            "candidate": report["candidate"],
            "prev": "prom_eval-0000",
            "from": "evaluating",
            "to": "probation",
            "promotion_class": "P2",
            "effect": "shadow",
            "gates": [gate],
            "reason": "retrieval regression on the sealed hold-out",
        }
        self.assertEqual(lc.validate_record(record), [])

    def test_report_is_deterministic(self):
        self.assertEqual(run(), run())

    def test_dev_runs_never_emit_a_gate(self):
        report = run(split="dev")
        self.assertIsNone(report["gate"])
        self.assertEqual(report["split"], "dev")

    def test_too_few_cases_is_insufficient_not_a_pass(self):
        report = run(policy={"min_cases": 100})
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))

    def test_the_gate_is_a_sign_test_not_zero_losses(self):
        # Statistics audit: one loss among many wins is noise, not a failure ...
        inputs = load()
        case = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        inputs["candidate_outputs"]["outputs"][case["id"]] = {"text": "master"}
        report = run(inputs)
        self.assertEqual(report["results"]["losses"], 1)
        self.assertEqual(report["verdict"], "pass")
        self.assertLess(report["gate"]["metrics"]["sign_p"], 0.05)
        # ... but too few wins over the losses is.
        outputs, base = (
            inputs["candidate_outputs"]["outputs"],
            inputs["baseline"]["outputs"],
        )
        for cid in sorted(set(outputs) & set(base) - {case["id"]})[:15]:
            outputs[cid] = base[cid]  # a win becomes a tie
        weak = run(inputs)
        self.assertEqual((weak["verdict"], weak["gate"]["result"]), ("fail", "fail"))
        self.assertGreaterEqual(weak["gate"]["metrics"]["sign_p"], 0.05)

    def test_missing_candidate_output_counts_as_failure(self):
        inputs = load()
        del inputs["candidate_outputs"]["outputs"]["case_static-tie"]
        self.assertEqual(run(inputs)["results"]["losses"], 1)


class RefusalTests(unittest.TestCase):
    def assertRefused(self, fragment, inputs=None, **options):
        with self.assertRaises(ev.EvalRefusal) as caught:
            run(inputs, **options)
        self.assertIn(fragment, str(caught.exception))

    def test_the_salt_is_drawn_after_the_candidate(self):
        early = dict(
            SALT_DRAW, at="2026-09-03T09:00:00Z"
        )  # the candidate's own instant
        self.assertRefused("drawn after the candidate", salt_draw=early)
        gate = run()["gate"]
        self.assertEqual(gate["salt_draw"], SALT_DRAW)
        cand = load()["candidate"]
        self.assertEqual(lc.salt_errors(gate, cand), [])
        self.assertIn("not after", lc.salt_errors(dict(gate, salt_draw=early), cand)[0])
        # The beacon really drives the split: another beacon draws another hold-out.
        other = dict(SALT_DRAW, source="agent-hq@" + "8" * 40)
        self.assertNotEqual(
            run(salt_draw=other)["holdout_digest"], run()["holdout_digest"]
        )

    def test_only_cases_anchored_before_the_draw_enter_a_beaconed_holdout(self):
        inputs = load()
        cases = {c["id"]: c for c in inputs["cases"]}
        late = cases["case_static-tie"]["experience"]
        for exp in inputs["experiences"]:
            if exp["id"] == late:
                exp["at"] = "2026-09-04T00:00:01Z"  # after SALT_DRAW["at"]
                exp["observed_at"] = "2026-09-04T00:00:02Z"
        unanchored = dict(
            copy.deepcopy(cases["case_static-tie"]),
            id="case_unanchored",
            experience=None,
            input_ref="synthetic:memory-eval-example/unanchored",
        )
        inputs["cases"].append(unanchored)
        report = run(inputs)
        self.assertEqual(
            report["cases"]["after_draw"],
            1
            + (lc.split_of(unanchored["split_key"], SALT_DRAW["source"]) == "holdout"),
        )
        self.assertNotIn(late, report["gate"]["anchors"])
        self.assertRefused("draws its split from a beacon", salt_draw=None)

    def test_unresolvable_training_evidence_refuses(self):
        inputs = load()
        inputs["experiences"] = inputs["experiences"][2:]
        self.assertRefused("exclusion unprovable", inputs)

    def test_a_named_genome_must_be_supplied(self):
        inputs = load()
        inputs["candidate"]["genome"] = "gen_missing-0001"
        self.assertRefused("pass exactly that genome", inputs)

    def test_genome_training_evidence_is_excluded_too(self):
        inputs = load()
        target = next(
            c for c in inputs["cases"] if c["id"] == "case_workflow-knowledge-extract"
        )
        genome = {
            "schema": "candidate-genome/v1",
            "id": "gen_memory-eval-0001",
            "at": "2026-09-03T09:05:00Z",
            "producer": inputs["candidate"]["producer"],
            "parent": {"example-config": "c" * 40},
            "parent_genome": None,
            "changes": {
                "memory": [{"repo": "example-config", "path": "m.md", "op": "add"}]
            },
            "candidates": [inputs["candidate"]["id"]],
            "training_evidence": {"experiences": [target["experience"]]},
        }
        inputs["candidate"]["genome"] = genome["id"]
        report = run(inputs, genome=genome)
        self.assertNotIn(target["experience"], report["anchors"])
        self.assertEqual(report["cases"]["excluded_training"], 2)

    def test_a_case_cannot_move_across_the_split(self):
        inputs = load()
        anchored = next(c for c in inputs["cases"] if c["experience"])
        anchored["split_key"] = "moved"
        self.assertRefused("cannot move across the split", inputs)

    def test_an_inconsistent_experience_ledger_refuses(self):
        inputs = load()
        moved = copy.deepcopy(inputs["experiences"][0])
        moved["observed_at"] = "2026-09-03T00:00:00Z"
        moved["split_key"] = "elsewhere"
        inputs["experiences"].append(moved)
        self.assertRefused("inconsistent", inputs)

    def test_duplicate_case_ids_refuse(self):
        inputs = load()
        inputs["cases"].append(copy.deepcopy(inputs["cases"][0]))
        self.assertRefused("duplicate case id", inputs)

    def test_mixed_suites_and_mismatched_outputs_refuse(self):
        inputs = load()
        inputs["cases"][0] = dict(inputs["cases"][0], suite="another-suite")
        self.assertRefused("one suite per run", inputs)
        inputs = load()
        inputs["baseline"]["variant"] = "candidate"
        self.assertRefused("baseline outputs", inputs)

    def test_judge_cases_need_labels_from_someone_other_than_the_learner(self):
        inputs = load()
        case = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        case["oracle"] = {"kind": "judge"}
        self.assertRefused("without a baseline label", inputs)
        learner = dict(JUDGE, session=inputs["candidate"]["producer"]["session"])
        self.assertRefused(
            "learner's own session",
            inputs,
            labels=[
                labels("baseline", {case["id"]: "pass"}, learner),
                labels("candidate", {case["id"]: "pass"}, learner),
            ],
        )

    def test_any_label_demotes_the_run_from_oracle(self):
        inputs = load()
        case = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        case["oracle"] = {"kind": "judge"}
        report = run(
            inputs,
            labels=[
                labels("baseline", {case["id"]: "pass"}),
                labels("candidate", {case["id"]: "pass"}),
            ],
        )
        self.assertEqual(report["tier"], "llm_judge")
        self.assertEqual(report["gate"]["evaluator"]["kind"], "llm_judge")


class ReviewRegressionTests(unittest.TestCase):
    """Defects found by the #497 review lenses; each pins its fix."""

    def assertRefused(self, fragment, inputs=None, **options):
        with self.assertRaises(ev.EvalRefusal) as caught:
            run(inputs, **options)
        self.assertIn(fragment, str(caught.exception))

    def genome(self, inputs, gid, evidence):
        return {
            "schema": "candidate-genome/v1",
            "id": gid,
            "at": "2026-09-03T09:05:00Z",
            "producer": dict(inputs["candidate"]["producer"], session="generator-1"),
            "parent": {"example-config": "c" * 40},
            "parent_genome": None,
            "changes": {
                "memory": [{"repo": "example-config", "path": "m.md", "op": "add"}]
            },
            "candidates": [inputs["candidate"]["id"]],
            "training_evidence": {"experiences": evidence},
        }

    def test_only_the_named_genome_is_accepted(self):
        inputs = load()
        inputs["candidate"]["genome"] = "gen_named-0001"
        other = self.genome(inputs, "gen_other-0001", inputs["candidate"]["evidence"])
        self.assertRefused("pass exactly that genome", inputs, genome=other)

    def test_outputs_from_a_genome_require_that_genome(self):
        inputs = load()
        inputs["candidate_outputs"]["variant_ref"] = "gen:gen_ran-0001"
        self.assertRefused("runs as gen_ran-0001", inputs)

    def test_an_anchor_missing_from_the_ledger_refuses(self):
        inputs = load()
        anchored = next(c for c in inputs["cases"] if c["experience"])
        inputs["experiences"] = [
            e for e in inputs["experiences"] if e["id"] != anchored["experience"]
        ]
        self.assertRefused("not in the ledger", inputs)

    def test_an_invalid_pattern_refuses(self):
        inputs = load()
        case = next(c for c in inputs["cases"] if c["oracle"]["kind"] == "regex")
        case["oracle"]["pattern"] = "(?i"
        self.assertRefused("invalid pattern", inputs)

    def test_labels_never_claim_to_be_an_oracle(self):
        record = labels(
            "baseline", {"case_static-tie": "pass"}, dict(JUDGE, kind="oracle")
        )
        self.assertTrue(lc.validate_record(record))

    def test_labels_from_the_genome_producer_are_the_learners(self):
        inputs = load()
        case = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        case["oracle"] = {"kind": "judge"}
        genome = self.genome(inputs, "gen_mine-0001", inputs["candidate"]["evidence"])
        inputs["candidate"]["genome"] = genome["id"]
        mine = dict(JUDGE, session="generator-1")
        self.assertRefused(
            "learner's own session",
            inputs,
            genome=genome,
            labels=[
                labels(v, {case["id"]: "pass"}, mine) for v in ("baseline", "candidate")
            ],
        )

    def test_absent_text_never_passes_a_text_oracle(self):
        for oracle in (
            {"kind": "contains_none", "needles": ["3.9"]},
            {"kind": "regex", "pattern": "^$"},
            {"kind": "exact", "expected": ""},
        ):
            self.assertFalse(
                ev.grade({"id": "case_x", "oracle": oracle}, {"tokens": 1})[0]
            )
        abstain = {"kind": "abstain", "expected_abstain": False}
        self.assertFalse(ev.grade({"id": "case_x", "oracle": abstain}, {})[0])
        self.assertTrue(
            ev.grade({"id": "case_x", "oracle": abstain}, {"abstained": False})[0]
        )

    def test_an_errored_output_fails_a_judge_case(self):
        inputs = load()
        case = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        case["oracle"] = {"kind": "judge"}
        inputs["candidate_outputs"]["outputs"][case["id"]] = {"error": "crashed"}
        report = run(
            inputs,
            labels=[labels(v, {case["id"]: "pass"}) for v in ("baseline", "candidate")],
        )
        self.assertEqual(report["results"]["losses"], 1)

    def test_policy_is_bounded_and_recorded_in_the_gate(self):
        self.assertRefused("min_cases is at least 1", policy={"min_cases": 0})
        self.assertRefused("max_sign_p in (0, 1]", policy={"max_sign_p": 0})
        loose = run(policy={"max_sign_p": 0.5})
        self.assertEqual(loose["gate"]["metrics"]["max_sign_p"], 0.5)
        self.assertNotEqual(loose["id"], run()["id"])

    def test_the_named_evaluator_does_not_depend_on_order(self):
        inputs = load()
        case = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        case["oracle"] = {"kind": "judge"}
        a, b = dict(JUDGE, session="judge-A"), dict(JUDGE, session="judge-B")
        one = [
            labels("baseline", {case["id"]: "pass"}, a),
            labels("candidate", {case["id"]: "pass"}, b),
        ]
        self.assertEqual(
            run(copy.deepcopy(inputs), labels=one)["evaluator"]["session"], "judge-A"
        )
        self.assertEqual(
            run(inputs, labels=list(reversed(one)))["evaluator"]["session"], "judge-A"
        )

    def test_run_records_keep_their_gate_consistent(self):
        report = run()
        for change in (
            {"tier": "llm_judge"},
            {"gate_name": "offline_eval"},
            {"gate": None},
        ):
            self.assertTrue(
                lc.validate_record(dict(copy.deepcopy(report), **change)), change
            )

    def test_maximum_bounds_fractions(self):
        case = copy.deepcopy(load()["cases"][0])
        case["oracle"]["min_recall"] = 1.5
        self.assertTrue(any("above 1" in e for e in lc.validate_record(case)))

    def test_clones_of_one_case_count_once(self):
        inputs = load()
        base = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        inputs["cases"] = [
            dict(copy.deepcopy(base), id=f"case_clone-{i:06d}") for i in range(10)
        ]
        for key in ("baseline", "candidate_outputs"):
            inputs[key]["outputs"] = {
                c["id"]: {"text": "main"} for c in inputs["cases"]
            }
        report = run(inputs)
        self.assertEqual(report["cases"]["distinct_inputs"], 1)
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))

    def test_clones_cannot_inflate_the_sign_test(self):
        # Review of #512: 19 tie inputs plus one winning input cloned 5 times
        # once passed (5 wins, p = 0.031); clones are one piece of evidence.
        inputs = load()
        base = next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
        cases = [
            dict(
                copy.deepcopy(base),
                id=f"case_tie-{i:06d}",
                input_ref=f"synthetic:t/{i}",
            )
            for i in range(19)
        ] + [
            dict(copy.deepcopy(base), id=f"case_win-{i:06d}", input_ref="synthetic:w")
            for i in range(5)
        ]
        inputs["cases"] = cases
        inputs["baseline"]["outputs"] = {c["id"]: {"text": "main"} for c in cases}
        inputs["candidate_outputs"]["outputs"] = {
            c["id"]: {"text": "main"} for c in cases
        }
        for c in cases[19:]:
            inputs["baseline"]["outputs"][c["id"]] = {"text": "master"}
        report = run(inputs, gate="offline_eval")
        self.assertEqual(
            (report["cases"]["clones"], report["cases"]["distinct_inputs"]), (4, 20)
        )
        self.assertEqual((report["results"]["wins"], report["verdict"]), (1, "fail"))

    def test_experience_observations_order_by_instant_not_text(self):
        first = copy.deepcopy(load()["experiences"][0])
        first["observed_at"] = "2026-09-02T00:00:00Z"
        later = copy.deepcopy(first)
        later["observed_at"] = "2026-09-02T00:00:00.5Z"
        later["outcome"]["matured"] = None
        later["outcome"]["immediate"] = "failed"
        by_id, errors = lc.fold_experiences([later, first])
        self.assertEqual(
            (errors, by_id[first["id"]]["outcome"]["immediate"]), ([], "failed")
        )


class OracleTests(unittest.TestCase):
    def grade(self, oracle, output):
        return ev.grade({"id": "case_x", "oracle": oracle}, output)[0]

    def test_each_deterministic_oracle(self):
        self.assertTrue(self.grade({"kind": "exact", "expected": "a"}, {"text": " a "}))
        self.assertFalse(self.grade({"kind": "exact", "expected": "a"}, {"text": "A"}))
        self.assertTrue(
            self.grade({"kind": "contains_all", "needles": ["X", "y"]}, {"text": "x Y"})
        )
        self.assertFalse(
            self.grade({"kind": "contains_none", "needles": ["old"]}, {"text": "OLD"})
        )
        self.assertTrue(
            self.grade({"kind": "regex", "pattern": "^v[0-9]"}, {"text": "v2"})
        )
        self.assertTrue(
            self.grade(
                {"kind": "abstain", "expected_abstain": True}, {"abstained": True}
            )
        )
        self.assertFalse(
            self.grade({"kind": "abstain", "expected_abstain": True}, {"text": "sure"})
        )
        self.assertTrue(
            self.grade({"kind": "numeric", "at_least": 1, "at_most": 2}, {"value": 2})
        )
        self.assertFalse(self.grade({"kind": "numeric", "at_least": 1}, {}))

    def test_set_and_ranked_oracles(self):
        set_oracle = {
            "kind": "set_match",
            "expected_items": ["a", "b"],
            "min_precision": 0.6,
        }
        self.assertTrue(self.grade(set_oracle, {"items": ["a", "b", "c"]}))
        self.assertFalse(self.grade(set_oracle, {"items": ["a", "b", "c", "d"]}))
        ranked = {"kind": "ranked_recall", "expected_items": ["m"], "k": 1}
        self.assertTrue(self.grade(ranked, {"items": ["m", "x"]}))
        self.assertFalse(self.grade(ranked, {"items": ["x", "m"]}))

    def test_set_match_forbids_items(self):
        keeps = {
            "kind": "set_match",
            "expected_items": ["a.py#L0"],
            "forbidden_items": ["b.py#L1"],
        }
        self.assertTrue(self.grade(keeps, {"items": ["a.py#L0", "c.py#L2"]}))
        self.assertFalse(self.grade(keeps, {"items": ["a.py#L0", "b.py#L1"]}))
        drops = {"kind": "set_match", "forbidden_items": ["b.py#L1"]}
        self.assertTrue(self.grade(drops, {"items": []}))
        self.assertFalse(self.grade(drops, {}))
        self.assertFalse(self.grade(drops, {"items": ["b.py#L1"]}))
        case = copy.deepcopy(load()["cases"][0])
        case["oracle"] = {"kind": "set_match"}
        self.assertTrue(lc.validate_record(case))
        case["oracle"] = drops
        self.assertEqual(lc.validate_record(case), [])

    def test_missing_and_errored_outputs_fail(self):
        self.assertFalse(self.grade({"kind": "exact", "expected": "a"}, None))
        self.assertFalse(
            self.grade(
                {"kind": "exact", "expected": "a"}, {"text": "a", "error": "boom"}
            )
        )

    def test_sign_test(self):
        self.assertEqual(ev.sign_test(0, 0), 1.0)
        self.assertAlmostEqual(ev.sign_test(15, 0), 2 / 2**15)
        self.assertEqual(ev.sign_test(3, 3), 1.0)


class ProceduralTests(unittest.TestCase):
    """A proposed skill replayed on historical tasks it was not generated from."""

    def suite(self):
        inputs = load()
        procedural = []
        for n in range(20):
            case = copy.deepcopy(
                next(c for c in inputs["cases"] if c["id"] == "case_static-tie")
            )
            case.update(
                id=f"case_proc-{n:04d}",
                layer="procedural",
                category="task",
                input_ref=f"synthetic:procedure/{n}",
                oracle={
                    "kind": "procedure",
                    "max_turns": 12,
                    "require_recovery": n == 0,
                },
            )
            procedural.append(case)
        inputs["cases"] = procedural
        inputs["baseline"]["outputs"] = {
            c["id"]: {
                "completed": n % 2 == 0,
                "turns": 15,
                "recovered": False,
                "tokens": 9000,
            }
            for n, c in enumerate(procedural)
        }
        inputs["candidate_outputs"]["outputs"] = {
            c["id"]: {"completed": True, "turns": 8, "recovered": True, "tokens": 6000}
            for c in procedural
        }
        return inputs

    def test_the_skill_is_judged_on_completion_turns_recovery_and_cost(self):
        report = run(self.suite(), gate="offline_eval")
        self.assertEqual(report["verdict"], "pass")
        block = report["results"]["procedural"]
        self.assertEqual(block["n"], 20)
        self.assertEqual(block["baseline"]["completion_rate"], 0.5)
        self.assertEqual(block["candidate"]["completion_rate"], 1.0)
        self.assertEqual(
            (block["baseline"]["turns_mean"], block["candidate"]["turns_mean"]), (15, 8)
        )
        self.assertEqual(block["candidate"]["recovery_rate"], 1.0)
        self.assertEqual(block["candidate"]["tokens_mean"], 6000)
        # Baseline completions ran over max_turns, so none of them pass.
        self.assertEqual(report["results"]["baseline"]["passed"], 0)

    def test_a_cost_mean_says_how_many_cases_reported_it(self):
        inputs = self.suite()
        ids = [c["id"] for c in inputs["cases"]]
        for case in ids:
            inputs["baseline"]["outputs"][case].update(tokens=200, seconds=2)
            inputs["candidate_outputs"]["outputs"][case].update(tokens=5, seconds=0.1)
        full = run(inputs, gate="offline_eval")["results"]["cost"]
        self.assertEqual(
            full["paired"]["tokens"],
            {"cases": 20, "baseline_mean": 200, "candidate_mean": 5},
        )
        # The candidate now reports one cheap case; the baseline's was dear.
        for case in ids[1:]:
            for field in ("tokens", "seconds"):
                del inputs["candidate_outputs"]["outputs"][case][field]
        inputs["baseline"]["outputs"][ids[0]].update(tokens=4, seconds=0.05)
        report = run(inputs, gate="offline_eval")
        cost = report["results"]["cost"]
        for field in ("tokens", "seconds"):
            self.assertEqual(cost["baseline"][f"{field}_cases"], 20)
            self.assertEqual(cost["candidate"][f"{field}_cases"], 1)
        self.assertEqual(cost["candidate"]["tokens_mean"], 5)
        # On the one shared case the candidate cost more, not 40 times less.
        self.assertEqual(
            cost["paired"],
            {
                "tokens": {"cases": 1, "baseline_mean": 4, "candidate_mean": 5},
                "seconds": {"cases": 1, "baseline_mean": 0.05, "candidate_mean": 0.1},
            },
        )
        block = report["results"]["procedural"]["candidate"]
        self.assertEqual((block["tokens_mean"], block["tokens_cases"]), (5, 1))
        self.assertEqual(lc.validate_record(report), [])

    def test_arms_that_never_overlap_have_no_paired_cost(self):
        inputs = self.suite()
        for n, case in enumerate(c["id"] for c in inputs["cases"]):
            silent = "baseline" if n % 2 else "candidate_outputs"
            del inputs[silent]["outputs"][case]["tokens"]
        cost = run(inputs, gate="offline_eval")["results"]["cost"]
        self.assertEqual(cost["baseline"]["tokens_cases"], 10)
        self.assertEqual(cost["candidate"]["tokens_cases"], 10)
        self.assertEqual(
            cost["paired"]["tokens"],
            {"cases": 0, "baseline_mean": None, "candidate_mean": None},
        )

    def test_a_missing_or_failed_output_is_absent_from_cost_not_free(self):
        inputs = self.suite()
        ids = [c["id"] for c in inputs["cases"]]
        outputs = inputs["candidate_outputs"]["outputs"]
        del outputs[ids[1]]
        outputs[ids[2]] = {"error": "timeout"}
        outputs[ids[3]] = {"error": "timeout", "tokens": 90000}
        outputs[ids[4]] = {"completed": True, "tokens": 0}
        cost = run(inputs, gate="offline_eval")["results"]["cost"]
        self.assertEqual(cost["candidate"]["tokens_cases"], 18)
        self.assertEqual(cost["candidate"]["tokens_mean"], (16 * 6000 + 90000 + 0) / 18)
        self.assertEqual(cost["paired"]["tokens"]["cases"], 18)
        self.assertEqual(cost["paired"]["tokens"]["baseline_mean"], 9000)

    def test_cost_counts_only_the_selected_cases(self):
        inputs = load()
        for variant in ("baseline", "candidate_outputs"):
            for output in inputs[variant]["outputs"].values():
                output["tokens"] = 7
        report = run(inputs)
        self.assertLess(report["cases"]["evaluated"], report["cases"]["total"])
        for part in ("baseline", "candidate"):
            self.assertEqual(
                report["results"]["cost"][part]["tokens_cases"],
                report["cases"]["evaluated"],
            )

    def test_procedure_oracle(self):
        def grade(output, **oracle):
            case = {"id": "case_x", "oracle": {"kind": "procedure", **oracle}}
            return ev.grade(case, output)[0]

        self.assertTrue(grade({"completed": True}))
        self.assertFalse(grade({"completed": False}))
        self.assertFalse(grade({}))
        self.assertTrue(grade({"completed": True, "turns": 0}, max_turns=3))
        self.assertFalse(grade({"completed": True}, max_turns=3))
        self.assertFalse(grade({"completed": True, "turns": 4}, max_turns=3))
        self.assertFalse(
            grade({"completed": True, "recovered": None}, require_recovery=True)
        )
        self.assertTrue(
            grade({"completed": True, "recovered": True}, require_recovery=True)
        )

    def test_training_tasks_are_excluded_from_a_skills_evaluation(self):
        inputs = self.suite()
        anchored = load()["cases"]
        leak = next(c for c in anchored if c["id"] == "case_leak-training")
        inputs["cases"].append(dict(copy.deepcopy(leak), oracle={"kind": "procedure"}))
        inputs["candidate_outputs"]["outputs"][leak["id"]] = {"completed": True}
        report = run(inputs, gate="offline_eval")
        self.assertEqual(report["cases"]["excluded_training"], 1)

    def test_errored_and_unfinished_runs_do_not_flatter_the_block(self):
        inputs = self.suite()
        first = inputs["cases"][0]["id"]
        inputs["candidate_outputs"]["outputs"][first] = {
            "completed": True,
            "turns": 1,
            "error": "crashed",
        }
        block = run(inputs, gate="offline_eval")["results"]["procedural"]
        self.assertEqual(block["candidate"]["completion_rate"], 0.95)
        self.assertEqual(block["candidate"]["turns_mean"], 8)

    def test_recovery_rate_counts_only_cases_that_needed_recovery(self):
        inputs = self.suite()  # only the first case requires recovery
        for key, output in inputs["candidate_outputs"]["outputs"].items():
            output["recovered"] = key == inputs["cases"][0]["id"]
        block = run(inputs, gate="offline_eval")["results"]["procedural"]
        self.assertEqual(block["candidate"]["recovery_rate"], 1.0)

    def test_no_case_requiring_recovery_means_no_recovery_rate(self):
        inputs = self.suite()
        for case in inputs["cases"]:
            case["oracle"].pop("require_recovery", None)
        block = run(inputs, gate="offline_eval")["results"]["procedural"]
        self.assertIsNone(block["candidate"]["recovery_rate"])

    def test_no_procedural_cases_no_block(self):
        self.assertIsNone(run()["results"]["procedural"])


class CommandLineTests(unittest.TestCase):
    def cli(self, *extra):
        argv = [
            "--cases",
            str(SUITE / "cases.jsonl"),
            "--baseline",
            str(SUITE / "baseline-outputs.json"),
            "--candidate-outputs",
            str(SUITE / "candidate-outputs.json"),
            "--candidate",
            str(SUITE / "candidate.json"),
            "--experiences",
            str(SUITE / "experiences.jsonl"),
            "--gate",
            "retrieval_regression",
            "--at",
            AT,
            "--salt-source",
            SALT_DRAW["source"],
            "--salt-at",
            SALT_DRAW["at"],
            *extra,
        ]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ev.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes(self):
        code, out, _ = self.cli()
        self.assertEqual((code, json.loads(out)["verdict"]), (0, "pass"))
        self.assertEqual(self.cli("--min-cases", "100")[0], 3)
        self.assertEqual(self.cli("--at", "yesterday")[0], 2)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({"schema": "eval-outputs/v1"}), "utf-8")
            code, _, err = self.cli("--baseline", str(bad))
            self.assertEqual(code, 2)
            self.assertIn("refused", err)

    def test_nonfinite_thresholds_refuse_without_a_report(self):
        for value in ("nan", "inf", "-inf"):
            with self.subTest(value=value):
                code, out, err = self.cli("--min-delta=" + value)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("refused", err)

    def test_record_extensions_refuse_values_that_cannot_be_published_as_json(self):
        cycle = []
        cycle.append(cycle)
        for value in (float("inf"), {"unsupported"}, cycle):
            record = load()["baseline"]
            record["ext"] = {"fixture": {"value": value}}
            with self.subTest(value_type=type(value).__name__):
                self.assertTrue(
                    any(
                        "not finite JSON" in error
                        for error in lc.validate_record(record)
                    )
                )

    def test_record_extensions_preserve_finite_values_and_large_integers(self):
        record = load()["baseline"]
        record["ext"] = {"fixture": {"finite": 1e308, "large_integer": 10**1000}}
        self.assertEqual(lc.validate_record(record), [])

    def test_finite_cost_overflow_refuses_without_a_report(self):
        inputs = load()
        with tempfile.TemporaryDirectory() as temporary:
            files = []
            for variant in ("baseline", "candidate_outputs"):
                for row in inputs[variant]["outputs"].values():
                    row["seconds"] = 1e308
                self.assertEqual(lc.validate_record(inputs[variant]), [])
                path = Path(temporary) / f"{variant}.json"
                path.write_text(
                    json.dumps(inputs[variant], allow_nan=False), encoding="utf-8"
                )
                files.append(path)
            code, out, err = self.cli(
                "--baseline", str(files[0]), "--candidate-outputs", str(files[1])
            )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("refused", err)


if __name__ == "__main__":
    unittest.main()
