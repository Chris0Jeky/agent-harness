"""System evaluation: candidate-arm runs against baseline-arm runs."""

import copy
import importlib.util
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "learning_system", ROOT / "scripts" / "learning_system.py"
)
ls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ls)
lc = ls.contracts
promote_spec = importlib.util.spec_from_file_location(
    "learning_promote", ROOT / "scripts" / "learning_promote.py"
)
lp = importlib.util.module_from_spec(promote_spec)
promote_spec.loader.exec_module(lp)

EXAMPLES = ROOT / "schemas" / "learning" / "examples"
BASE, CAND = "baseline:example", "gen:gen_example-0001"
AT = "2026-09-20T00:00:00Z"
CUTOFF = "2026-09-08T11:05:00Z"
HIST_AT = "2026-09-01T10:20:00Z"
HIST_OBS = "2026-09-08T10:00:00Z"
POST_AT = "2026-09-12T10:20:00Z"
POST_OBS = "2026-09-12T12:00:00Z"


def candidate():
    return copy.deepcopy(lc.read_records(EXAMPLES / "learning-candidate.json")[0])


def genome():
    return copy.deepcopy(lc.read_records(EXAMPLES / "candidate-genome.json")[0])


def run(key, variant, immediate="merged", matured="clean", corrected=False, **extra):
    record = copy.deepcopy(lc.read_records(EXAMPLES / "estate-experience.json")[0])
    record["source"] = {"kind": "muse-job", "key": key}
    record["id"] = lc.experience_id("muse-job", key)
    record["at"] = POST_AT
    record["observed_at"] = POST_OBS
    record["variant"] = variant
    record["outcome"] = {
        "immediate": immediate,
        "matured": matured,
        "regression": False,
    }
    record["feedback"] = [
        {"kind": "triage_verdict", "ref": "coordinator-item:f-1", "signal": "confirmed"}
    ]
    if corrected:
        record["feedback"].append(
            {
                "kind": "owner_correction",
                "ref": "claude-session:x",
                "signal": "corrected",
                "key": "k",
            }
        )
    record.update(extra)
    if "started_at" not in extra:
        record["started_at"] = record["at"]
    return record


def arms(n=20, cand_reverts=0, base_reverts=0, cand_corrections=0):
    runs = []
    for i in range(n):
        runs.append(
            run(f"b{i}", BASE, matured="reverted" if i < base_reverts else "clean")
        )
        runs.append(
            run(
                f"c{i}",
                CAND,
                matured="reverted" if i < cand_reverts else "clean",
                corrected=i < cand_corrections,
            )
        )
    return runs


class CompareTests(unittest.TestCase):
    def compare(self, runs, **options):
        options.setdefault("genome", genome())
        return ls.compare(runs, candidate(), BASE, CAND, at=AT, **options)

    def test_matching_variant_labels_only_produce_observational_metrics(self):
        report = self.compare(arms())
        self.assertEqual(report.get("evidence_scope"), "observational")
        self.assertEqual((report["verdict"], report["gate"]), ("pass", None))
        self.assertEqual(report["arms"]["candidate"]["precision"], 1.0)
        self.assertEqual(lc.validate_record(report), [])

    def test_assignment_labels_cannot_upgrade_observational_evidence(self):
        runs = arms()
        for record in runs:
            record["joins"] = ["canary-assignment:claimed-cohort"]
        report = self.compare(runs)
        self.assertEqual(report.get("evidence_scope"), "observational")
        self.assertIsNone(report["gate"])
        runs[0]["canary_assignment"] = {
            "candidate": candidate()["id"],
            "genome": genome()["id"],
            "verified": True,
        }
        with self.assertRaises(ls.SystemRefusal):
            self.compare(runs)

    def test_more_reverts_fail(self):
        report = self.compare(arms(cand_reverts=2))
        self.assertEqual(report["verdict"], "fail")
        self.assertTrue(any("reverts rose" in r for r in report["reasons"]))
        self.assertIsNone(report["gate"])
        self.assertEqual(report["arms"]["candidate"]["success_rate"], 0.9)

    def test_more_owner_corrections_fail(self):
        report = self.compare(arms(cand_corrections=1))
        self.assertTrue(any("owner corrections rose" in r for r in report["reasons"]))

    def test_repeated_triage_verdicts_do_not_inflate_an_arm(self):
        runs = arms()
        for record in runs:
            record["feedback"].append(copy.deepcopy(record["feedback"][0]))
        report = self.compare(runs)
        for side in ("baseline", "candidate"):
            self.assertEqual(report["arms"][side]["confirmed"], 20)

    def test_tolerances_are_the_policy(self):
        report = self.compare(
            arms(cand_reverts=1),
            policy={"max_revert_rise": 0.1, "max_success_drop": 0.1},
        )
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["policy"]["max_revert_rise"], 0.1)

    def test_small_arms_are_insufficient(self):
        report = self.compare(arms(n=5))
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))

    def test_training_evidence_and_other_variants_stay_out(self):
        runs = arms()
        evidence = candidate()["evidence"][0]
        trained = run("trained", CAND)
        trained["id"] = evidence  # the candidate learned from this very run
        trained["source"] = {"kind": "x", "key": "y"}
        stray = run("stray", "gen:gen_other-0001")
        with self.assertRaises(ls.SystemRefusal):
            self.compare(
                runs + [trained]
            )  # an id that does not match its source refuses
        report = self.compare(runs + [stray])
        self.assertEqual(report["arms"]["candidate"]["runs"], 20)
        source = lc.read_records(EXAMPLES / "estate-experience.json")[0]
        own = dict(copy.deepcopy(source), variant=CAND)
        report = self.compare(runs + [own])
        self.assertEqual(
            (report["excluded_training"], report["arms"]["candidate"]["runs"]), (1, 20)
        )

    def test_refusals(self):
        with self.assertRaises(ls.SystemRefusal):
            ls.compare(arms(), candidate(), BASE, BASE)
        with self.assertRaises(ls.SystemRefusal):
            self.compare(arms(), policy={"min_runs": 0})

    def test_an_unmatured_arm_is_insufficient_not_a_silent_pass(self):
        runs = arms()
        for record in runs:
            if record["variant"] == CAND:
                record["outcome"]["matured"] = None
        report = self.compare(runs)
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))
        self.assertTrue(any("matured runs" in r for r in report["reasons"]))

    def historical_arms(self):
        runs = []
        for i in range(20):
            runs.append(
                run(
                    f"hb{i}",
                    BASE,
                    at=HIST_AT,
                    observed_at=HIST_OBS,
                )
            )
            runs.append(
                run(
                    f"hc{i}",
                    CAND,
                    at=HIST_AT,
                    observed_at=HIST_OBS,
                )
            )
        return runs

    def test_historical_runs_cannot_supply_a_canary_gate(self):
        report = self.compare(self.historical_arms())
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))
        self.assertEqual(report["arms"]["candidate"]["runs"], 0)
        self.assertEqual(report["arms"]["baseline"]["runs"], 0)

    def test_run_ending_before_cutoff_but_observed_after_is_ineligible(self):
        runs = []
        for i in range(20):
            runs.append(run(f"sb{i}", BASE, at=HIST_AT, observed_at=POST_OBS))
            runs.append(run(f"sc{i}", CAND, at=HIST_AT, observed_at=POST_OBS))
        report = self.compare(runs)
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))
        self.assertEqual(report["arms"]["candidate"]["runs"], 0)

    def test_run_starting_before_cutoff_but_ending_after_is_ineligible(self):
        runs = arms()
        for record in runs:
            record["started_at"] = HIST_AT
        report = self.compare(runs)
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))
        self.assertEqual(report["arms"]["candidate"]["runs"], 0)
        self.assertEqual(report["arms"]["baseline"]["runs"], 0)

    def test_missing_start_time_uses_end_time(self):
        runs = arms()
        for record in runs:
            del record["started_at"]
        self.assertEqual(self.compare(runs)["verdict"], "pass")

    def test_genome_later_than_candidate_sets_the_cutoff(self):
        # candidate.at is 11:00, genome.at is 11:05: a run at 11:02 is too early.
        runs = []
        for i in range(20):
            runs.append(
                run(
                    f"gb{i}",
                    BASE,
                    at="2026-09-08T11:02:00Z",
                    observed_at="2026-09-08T11:03:00Z",
                )
            )
            runs.append(
                run(
                    f"gc{i}",
                    CAND,
                    at="2026-09-08T11:02:00Z",
                    observed_at="2026-09-08T11:03:00Z",
                )
            )
        report = self.compare(runs)
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))

    def test_candidate_later_than_genome_sets_the_cutoff(self):
        cand = candidate()
        cand["at"] = "2026-09-10T11:00:00Z"
        runs = []
        for i in range(20):
            runs.append(
                run(
                    f"cb{i}",
                    BASE,
                    at="2026-09-09T10:00:00Z",
                    observed_at="2026-09-09T12:00:00Z",
                )
            )
            runs.append(
                run(
                    f"cc{i}",
                    CAND,
                    at="2026-09-09T10:00:00Z",
                    observed_at="2026-09-09T12:00:00Z",
                )
            )
        report = ls.compare(runs, cand, BASE, CAND, at=AT, genome=genome())
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))

    def test_absent_genome_uses_the_candidate_cutoff(self):
        cand = candidate()
        cand["genome"] = None
        early = []
        for i in range(20):
            early.append(
                run(
                    f"eb{i}",
                    BASE,
                    at="2026-09-08T10:30:00Z",
                    observed_at="2026-09-08T10:45:00Z",
                )
            )
            early.append(
                run(
                    f"ec{i}",
                    CAND,
                    at="2026-09-08T10:30:00Z",
                    observed_at="2026-09-08T10:45:00Z",
                )
            )
        report = ls.compare(early, cand, BASE, CAND, at=AT, genome=None)
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))
        report = ls.compare(arms(), cand, BASE, CAND, at=AT, genome=None)
        self.assertEqual(report["verdict"], "pass")
        self.assertIsNone(report["gate"])

    def test_exact_boundary_instants_are_eligible(self):
        runs = []
        for i in range(20):
            runs.append(run(f"xb{i}", BASE, at=CUTOFF, observed_at=CUTOFF))
            runs.append(run(f"xc{i}", CAND, at=CUTOFF, observed_at=CUTOFF))
        report = self.compare(runs)
        self.assertEqual(report["verdict"], "pass")
        self.assertIsNone(report["gate"])

    def test_timezone_equivalent_boundary_is_eligible(self):
        equiv = "2026-09-08T11:05:00.000000Z"
        runs = []
        for i in range(20):
            runs.append(run(f"zb{i}", BASE, at=equiv, observed_at=equiv))
            runs.append(run(f"zc{i}", CAND, at=equiv, observed_at=equiv))
        report = self.compare(runs)
        self.assertEqual(report["verdict"], "pass")

    def test_mixed_history_passes_only_on_eligible_runs(self):
        report = self.compare(self.historical_arms() + arms())
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["arms"]["candidate"]["runs"], 20)
        self.assertEqual(report["arms"]["baseline"]["runs"], 20)
        short = self.historical_arms() + arms(n=5)
        report = self.compare(short)
        self.assertEqual((report["verdict"], report["gate"]), ("insufficient", None))

    def test_malformed_artifact_time_refuses(self):
        bad = candidate()
        bad["at"] = "soon"
        with self.assertRaises(ls.SystemRefusal):
            ls.compare(arms(), bad, BASE, CAND, at=AT, genome=genome())
        missing = candidate()
        del missing["at"]
        with self.assertRaises(ls.SystemRefusal):
            ls.compare(arms(), missing, BASE, CAND, at=AT, genome=genome())
        bad_genome = genome()
        bad_genome["at"] = "not-a-time"
        with self.assertRaises(ls.SystemRefusal):
            ls.compare(arms(), candidate(), BASE, CAND, at=AT, genome=bad_genome)

    def test_revision_and_cutoff_identity(self):
        report = self.compare(arms())
        self.assertEqual(report["producer"]["model"], ls.TOOL)
        with mock.patch.object(ls, "TOOL", ls.TOOL + "-next"):
            self.assertNotEqual(report["id"], self.compare(arms())["id"])
        other_genome = genome()
        other_genome["at"] = "2026-09-08T11:05:00.000000Z"
        same = self.compare(arms(), genome=other_genome)
        self.assertEqual(report["id"], same["id"])
        later_genome = genome()
        later_genome["at"] = "2026-09-09T11:05:00Z"
        moved = self.compare(arms(), genome=later_genome)
        self.assertNotEqual(report["id"], moved["id"])

    def test_the_id_binds_the_evidence_behind_the_verdict(self):
        report = self.compare(arms())
        self.assertEqual(report["verdict"], "pass")

        def change(field, value):
            runs = arms()
            run = next(r for r in runs if r["variant"] == CAND)
            run[field] = value
            return runs

        reverted = {"immediate": "merged", "matured": "reverted", "regression": True}
        correction = {
            "kind": "owner_correction",
            "ref": "claude-session:x",
            "signal": "corrected",
            "key": "k",
        }
        example = arms(1)[0]
        ledgers = {
            "outcome": change("outcome", reverted),
            "feedback": change("feedback", example["feedback"] + [correction]),
            "cost": change("cost", {**example["cost"], "seconds": 1}),
        }
        reports = {name: self.compare(runs) for name, runs in ledgers.items()}
        # Same run ids and observation times throughout, so only the content differs.
        for name, runs in ledgers.items():
            self.assertEqual(
                [(r["id"], r["observed_at"]) for r in runs],
                [(r["id"], r["observed_at"]) for r in arms()],
                name,
            )
        self.assertEqual(reports["outcome"]["verdict"], "fail")
        self.assertEqual(reports["feedback"]["verdict"], "fail")
        ids = [report["id"]] + [r["id"] for r in reports.values()]
        self.assertEqual(len(set(ids)), len(ids))

    def test_the_id_binds_which_arm_a_run_was_in(self):
        runs = arms()
        swapped = copy.deepcopy(runs)
        for record in swapped:
            record["variant"] = BASE if record["variant"] == CAND else CAND
        self.assertNotEqual(self.compare(runs)["id"], self.compare(swapped)["id"])

    def test_the_id_binds_the_excluded_training_count(self):
        trained = run("trained", CAND)
        learned = candidate()
        learned["evidence"] = learned["evidence"] + [trained["id"]]
        with_training = ls.compare(
            arms() + [trained], learned, BASE, CAND, at=AT, genome=genome()
        )
        without = ls.compare(arms(), learned, BASE, CAND, at=AT, genome=genome())
        self.assertEqual(
            with_training["excluded_training"], without["excluded_training"] + 1
        )
        self.assertNotEqual(with_training["id"], without["id"])

    def test_the_id_ignores_input_and_key_order_and_the_report_time(self):
        report = self.compare(arms())
        reordered = [dict(reversed(list(r.items()))) for r in reversed(arms())]
        self.assertEqual(report["id"], self.compare(reordered)["id"])
        later = ls.compare(
            arms(), candidate(), BASE, CAND, at="2026-10-01T00:00:00Z", genome=genome()
        )
        self.assertEqual({**later, "at": AT}, report)

    def test_a_run_cannot_leave_its_arm_when_re_observed(self):
        runs = arms()
        later = copy.deepcopy(next(r for r in runs if r["variant"] == CAND))
        later.update(observed_at="2026-09-30T00:00:00Z")
        del later["variant"]
        with self.assertRaises(ls.SystemRefusal) as caught:
            self.compare(runs + [later])
        self.assertIn("variant differs", str(caught.exception))

    def test_the_candidate_variant_is_the_candidates_genome(self):
        with self.assertRaises(ls.SystemRefusal) as caught:
            ls.compare(arms(), candidate(), BASE, "gen:gen_other-0001", at=AT)
        self.assertIn("runs as gen:gen_example-0001", str(caught.exception))

    def test_observational_report_cannot_supply_a_promotion_gate(self):
        report = self.compare(arms())
        with self.assertRaises(lp.PromotionRefusal):
            lp.gate_results([report], candidate())

    def legacy_report(self):
        return lc.read_records(
            ROOT / "schemas" / "learning" / "compat" / "accept" / "system-run-v1.jsonl"
        )[0]

    def test_legacy_report_cannot_authorize_promotion_by_omitting_scope(self):
        report = self.legacy_report()
        self.assertNotIn("evidence_scope", report)
        self.assertEqual(lc.validate_record(report), [])  # archival read compatibility
        records = lc.read_records(EXAMPLES / "promotion-chain.jsonl")[:2]
        for item in (report, report["gate"]):
            with self.subTest(form="report" if "schema" in item else "gate"):
                with self.assertRaises(lp.PromotionRefusal):
                    lp.next_record(
                        candidate(),
                        records,
                        [item],
                        records[0]["producer"],
                        "2026-09-20T00:01:00Z",
                        genome=genome(),
                    )

    def test_a_legacy_system_gate_cannot_fold_leaving_canary(self):
        gate = self.legacy_report()["gate"]
        records = lc.read_records(EXAMPLES / "promotion-chain.jsonl")[:2]
        leaving = dict(
            copy.deepcopy(records[1]),
            id="prom_example-canary",
            prev=records[1]["id"],
            at="2026-09-20T00:01:00Z",
            **{"from": "canary", "to": "probation"},
        )
        leaving["gates"] = [gate]
        result = lc.fold(candidate(), records + [leaving], genome=genome())
        self.assertEqual(result.state, "canary")
        self.assertTrue(result.errors)
        self.assertEqual(result.effect, "shadow")

    def test_observational_report_cannot_carry_a_forged_canary_gate(self):
        report = self.legacy_report()
        report["evidence_scope"] = "observational"
        self.assertTrue(lc.validate_record(report))
        with self.assertRaises(lp.PromotionRefusal):
            lp.gate_results([report], candidate())

    def test_success_is_the_contract_definition(self):
        self.assertFalse(
            lc.experience_succeeded(run("x", BASE, immediate="failed", matured=None))
        )
        self.assertFalse(lc.experience_succeeded(run("y", BASE, matured="reverted")))
        self.assertTrue(
            lc.experience_succeeded(run("z", BASE, immediate="published", matured=None))
        )


class CommandLineTests(unittest.TestCase):
    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in arms()), "utf-8")
            argv = [
                "--experiences",
                str(path),
                "--candidate",
                str(EXAMPLES / "learning-candidate.json"),
                "--genome",
                str(EXAMPLES / "candidate-genome.json"),
                "--baseline-variant",
                BASE,
                "--candidate-variant",
                CAND,
                "--at",
                AT,
            ]
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(ls.main(argv), 0)
                report = json.loads(out.getvalue())
                self.assertEqual(report.get("evidence_scope"), "observational")
                self.assertIsNone(report["gate"])
                self.assertEqual(ls.main(argv + ["--min-runs", "50"]), 3)
                self.assertEqual(ls.main(argv[:-2] + ["--at", "soon"]), 2)


if __name__ == "__main__":
    unittest.main()
