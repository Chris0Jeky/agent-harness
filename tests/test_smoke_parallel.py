"""scripts/smoke_parallel.py: the smoke suite's own verdicts, with its static cases run at once."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import importlib.util
import io
from pathlib import Path
import re
import sys
import threading
import types
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "smoke_parallel.py"
spec = importlib.util.spec_from_file_location("smoke_parallel", SCRIPT)
parallel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(parallel)


def fake_smoke(cases, run_case):
    """The parts of smoke_test.py the driver touches: a matrix, then a later section."""
    smoke = types.SimpleNamespace(CASES=cases, run_case=run_case, seen=[])

    def main():
        for command, tier, flags, expected in smoke.CASES:
            smoke.seen.append((command, smoke.run_case(command, tier, flags)))
            if smoke.seen[-1][1] != expected:
                sys.exit(1)
        smoke.seen.append(("later", smoke.run_case("later", 1, project="p")))
        sys.exit(0)

    smoke.main = main
    return smoke


class DriverTests(unittest.TestCase):
    def run_driver(self, smoke, *argv):
        with mock.patch.object(parallel, "load_smoke", return_value=smoke):
            with self.assertRaises(SystemExit) as stop:
                parallel.main([*argv])
        return stop.exception.code

    def test_each_case_gets_its_own_answer_and_later_sections_run_live(self):
        cases = [(f"c{n}", n % 5, {"n": n}, f"c{n}/{n % 5}/{n}") for n in range(40)]

        def run_case(command, tier=1, flags=None, project=None):
            return project or f"{command}/{tier}/{flags['n']}"

        smoke = fake_smoke(cases, run_case)
        self.assertEqual(self.run_driver(smoke, "--jobs", "8"), 0)
        self.assertEqual(smoke.seen, [(c[0], c[3]) for c in cases] + [("later", "p")])
        self.assertIs(smoke.run_case, run_case)

    def test_a_wrong_verdict_still_fails_the_run(self):
        cases = [("a", 1, {}, "deny"), ("b", 1, {}, "deny"), ("c", 1, {}, "deny")]
        smoke = fake_smoke(cases, lambda c, *_: "allow" if c == "b" else "deny")
        self.assertEqual(self.run_driver(smoke), 1)
        self.assertEqual(smoke.seen, [("a", "deny"), ("b", "allow")])

    def test_a_case_that_cannot_run_stops_the_run(self):
        def run_case(command, *_):
            raise TimeoutError(command)

        smoke = fake_smoke([("a", 1, {}, "deny")], run_case)
        with mock.patch.object(parallel, "load_smoke", return_value=smoke):
            with self.assertRaisesRegex(TimeoutError, "a"):
                parallel.main([])

    def test_static_cases_really_overlap(self):
        meeting = threading.Barrier(3, timeout=30)  # passes only with three at once

        def run_case(command, *_, **__):
            if command != "later":
                meeting.wait()
            return "deny"

        smoke = fake_smoke([(c, 1, {}, "deny") for c in "abc"], run_case)
        self.assertEqual(self.run_driver(smoke, "--jobs", "3"), 0)

    def test_an_answer_is_never_given_to_another_case(self):
        smoke = types.SimpleNamespace(
            CASES=[("a", 1, {}, "deny"), ("b", 1, {}, "deny")],
            run_case=lambda *case: case,
        )
        with ThreadPoolExecutor(2) as pool:
            parallel.start_static_cases(smoke, pool)
            with self.assertRaisesRegex(RuntimeError, "expected"):
                smoke.run_case("b", 1, {})

    def test_the_real_suite_runs_its_static_matrix_first_and_unchanged(self):
        """The real `run_smoke`, stopped where its second section starts."""
        smoke = parallel.load_smoke()
        wanted = [case[0] for case in smoke.CASES]
        out = io.StringIO()

        class SecondSection(Exception):
            pass

        def report(event, **fields):
            if fields.get("name") not in (None, "static-command-matrix"):
                raise SecondSection

        with (
            mock.patch.object(smoke, "run_case", lambda command, *_: command),
            mock.patch.object(smoke, "report_progress", report),
            mock.patch.object(parallel, "load_smoke", return_value=smoke),
            redirect_stdout(out),
            self.assertRaises(SecondSection),
        ):
            parallel.main([])
        ran = re.findall(r"^  \[FAIL\] .*?expected=\S+ +got=", out.getvalue(), re.M)
        self.assertEqual(len(ran), len(wanted))


if __name__ == "__main__":
    unittest.main()
