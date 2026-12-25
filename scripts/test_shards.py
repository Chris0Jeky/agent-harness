"""Run one CI part of the unit tests; the parts together run every test exactly once.

CI's Verify job runs each part on every operating system in parallel. Nothing is selected
away: a module belongs to the part named in PARTS and every other module to "rest"; a
module that fails to import still runs, as an error, in the part its name selects.
`--list` prints the assignment.

    python scripts/test_shards.py rest      # run a part, verbose, exit 1 on failure
    python scripts/test_shards.py all       # run every part
    python scripts/test_shards.py --list    # module -> part, one per line

A part runs on every core (`--jobs N` to change that, `--jobs 1` for one plain unittest run).
Each module, or each class of a module in BY_CLASS, is a unit with a Python process of its own.
A unit that crashes, or loads another number of tests than discovery found, fails the part.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
# The exhaustive merge-gate model check alone took 8-11 of the 11-22 unit-test minutes per OS
# (CI runs of 18-19 Dec 2026), so it runs beside the rest instead of before it.
PARTS = {"test_merge_gate_model": "model"}
NAMES = ("model", "rest")
# The modules that take longest (Windows CI, 24 Dec 2026: 189, 136, 15 and 15 of 562 seconds).
# They start first and one class at a time, so no core is left waiting on a whole module.
BY_CLASS = (
    "test_harness",
    "test_prefix_wrapper_crossproduct",
    "test_floor_posture",
    "test_command_prefixes",
)
# What discovery puts in place of a module that cannot be imported, or skips itself on import.
_STAND_IN = re.compile(r"unittest\.loader\.(?:_FailedTest|ModuleSkipped)\.")
FINISHED = "unit finished, tests skipped: "


def _module(suite: unittest.TestSuite) -> str | None:
    for test in _tests(suite):
        test_id = test.id()
        if stand_in := _STAND_IN.match(test_id):
            return test_id[stand_in.end() :]
        return test_id.split(".", 1)[0]
    return None


def _tests(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _tests(item)
        else:
            yield item


def discover() -> unittest.TestSuite:
    """The same discovery as `python -m unittest discover -s tests -p "test_*.py"`."""
    return unittest.TestLoader().discover(str(TESTS), pattern="test_*.py")


def assignment(
    whole: unittest.TestSuite,
) -> list[tuple[str | None, str, unittest.TestSuite]]:
    rows = []
    for module_suite in whole:
        module = _module(module_suite)
        rows.append((module, PARTS.get(module or "", "rest"), module_suite))
    return rows


def part(name: str, whole: unittest.TestSuite | None = None) -> unittest.TestSuite:
    if name not in NAMES:
        raise ValueError(f"unknown part {name!r}; expected one of {', '.join(NAMES)}")
    return unittest.TestSuite(
        s for _, p, s in assignment(whole or discover()) if p == name
    )


def units(suite: unittest.TestSuite) -> dict[str, int]:
    """Unit name -> how many tests it holds, the slow modules' classes first."""
    found: dict[str, int] = {}
    for test in _tests(suite):
        test_id = test.id()
        if stand_in := _STAND_IN.match(test_id):
            name = test_id[stand_in.end() :]
        else:
            module, case = test_id.split(".")[:2]
            name = f"{module}.{case}" if module in BY_CLASS else module
        found[name] = found.get(name, 0) + 1
    slow = {module: rank for rank, module in enumerate(BY_CLASS)}
    order = sorted(found, key=lambda n: slow.get(n.split(".")[0], len(slow)))
    return {name: found[name] for name in order}


def run_unit(name: str, expected: int) -> int:
    """Run one unit in this process; the parent's count guards against a partial load."""
    sys.path.insert(1, str(TESTS))
    try:
        suite = unittest.TestLoader().loadTestsFromName(name)
    except unittest.SkipTest as reason:  # discovery counts such a module as one skip
        print(f"{name} ... skipped {str(reason)!r}\n\n{FINISHED}{expected}")
        return 0
    if suite.countTestCases() != expected:
        print(
            f"{name}: loaded {suite.countTestCases()} tests, discovery found {expected}",
            file=sys.stderr,
        )
        return 1
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    # Only a unit that got this far says so: a process that died early, whatever its exit
    # code, does not. Text the tests printed may still be waiting, and belongs above it.
    sys.stdout.flush()
    print(f"\n{FINISHED}{len(result.skipped)}", flush=True)
    return 0 if result.wasSuccessful() else 1


def spawn(name: str, expected: int) -> tuple[bool, int, bytes]:
    """(passed, tests skipped, output) of one unit run in a process of its own."""
    done = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--unit", name, str(expected)],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    finished = re.findall(rf"^{FINISHED}(\d+)\s*$".encode(), done.stdout, re.M)
    passed = done.returncode == 0 and bool(finished)
    return passed, int(finished[-1]) if finished else 0, done.stdout


def run_parallel(suite: unittest.TestSuite, jobs: int) -> int:
    started = time.monotonic()
    todo = units(suite)
    failed, skipped = [], 0
    pool = ThreadPoolExecutor(jobs)
    try:
        running = {pool.submit(spawn, name, todo[name]): name for name in todo}
        for number, future in enumerate(as_completed(running), 1):
            name = running[future]
            passed, unit_skipped, output = future.result()
            skipped += unit_skipped
            if not passed:
                failed.append(name)
            verdict = "ok" if passed else "FAILED"
            # Bytes, as the unit wrote them: its console encoding is its own business.
            sys.stdout.write(f"\n=== [{number}/{len(todo)}] {name}: {verdict}\n")
            sys.stdout.flush()
            sys.stdout.buffer.write(output)
            sys.stdout.flush()
    finally:
        pool.shutdown(cancel_futures=True)  # Ctrl-C starts no more units
    print(
        f"\n{suite.countTestCases()} tests in {len(todo)} units on {jobs} processes, "
        f"{time.monotonic() - started:.0f}s: "
        + (
            f"FAILED {', '.join(sorted(failed))}"
            if failed
            else f"OK (skipped={skipped})"
        )
    )
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    # Match `python -m unittest` run from the repository root: the root, not scripts/, leads sys.path.
    sys.path[0] = str(ROOT)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("part", nargs="?", choices=(*NAMES, "all"))
    what.add_argument("--list", action="store_true", help="print module -> part")
    what.add_argument("--unit", nargs=2, metavar=("NAME", "TESTS"), help="internal")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args(argv)
    if args.unit:
        return run_unit(args.unit[0], int(args.unit[1]))
    whole = discover()
    if args.list:
        for module, name, _ in assignment(whole):
            print(f"{module}\t{name}")
        return 0
    suite = whole if args.part == "all" else part(args.part, whole)
    if not suite.countTestCases():
        print(f"part {args.part!r} has no tests", file=sys.stderr)
        return 1
    if args.jobs > 1:
        return run_parallel(suite, args.jobs)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
