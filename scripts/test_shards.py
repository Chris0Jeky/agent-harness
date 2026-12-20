"""Run one CI part of the unit tests; the parts together run every test exactly once.

CI's Verify job runs each part on every operating system in parallel. Nothing is selected
away: a module belongs to the part named in PARTS and every other module to "rest"; a
module that fails to import still runs, as an error, in the part its name selects.
`--list` prints the assignment.

    python scripts/test_shards.py rest      # run a part, verbose, exit 1 on failure
    python scripts/test_shards.py --list    # module -> part, one per line
"""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
# The exhaustive merge-gate model check alone took 8-11 of the 11-22 unit-test minutes per OS
# (CI runs of 18-19 Dec 2026), so it runs beside the rest instead of before it.
PARTS = {"test_merge_gate_model": "model"}
NAMES = ("model", "rest")
_FAILED_IMPORT = "unittest.loader._FailedTest."


def _module(suite: unittest.TestSuite) -> str | None:
    for test in _tests(suite):
        test_id = test.id()
        if test_id.startswith(_FAILED_IMPORT):
            return test_id[len(_FAILED_IMPORT) :]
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


def main(argv: list[str]) -> int:
    # Match `python -m unittest` run from the repository root: the root, not scripts/, leads sys.path.
    sys.path[0] = str(ROOT)
    if argv == ["--list"]:
        for module, name, _ in assignment(discover()):
            print(f"{module}\t{name}")
        return 0
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    result = unittest.TextTestRunner(verbosity=2).run(part(argv[0]))
    if result.testsRun == 0:
        print(f"part {argv[0]!r} ran no tests", file=sys.stderr)
        return 1
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
