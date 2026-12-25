"""scripts/test_shards.py: the CI parts together run every discovered test exactly once."""

from contextlib import redirect_stdout
import importlib.util
import io
import os
import re
from pathlib import Path
import tempfile
import textwrap
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "test_shards.py"
spec = importlib.util.spec_from_file_location("test_shards", SCRIPT)
shards = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shards)


def ids(suite):
    return [test.id() for test in shards._tests(suite)]


class PartitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The reference is CI's old step, `unittest discover -s tests -p "test_*.py"`,
        # loaded here independently of the script's own discovery.
        cls.whole = unittest.TestLoader().discover(
            str(shards.TESTS), pattern="test_*.py"
        )
        cls.parts = {name: ids(shards.part(name)) for name in shards.NAMES}

    def test_the_parts_cover_every_test_exactly_once(self):
        joined = [test_id for name in shards.NAMES for test_id in self.parts[name]]
        self.assertEqual(sorted(joined), sorted(ids(self.whole)))
        self.assertEqual(len(joined), len(set(joined)))

    def test_every_named_module_exists_and_lands_in_its_part(self):
        for module, name in shards.PARTS.items():
            with self.subTest(module=module):
                self.assertTrue((shards.TESTS / f"{module}.py").is_file())
                self.assertTrue(self.parts[name])
                self.assertTrue(
                    all(t.split(".", 1)[0] == module for t in self.parts[name])
                )

    def test_an_unnamed_or_unimportable_module_runs_in_rest(self):
        failed = unittest.TestLoader().loadTestsFromName("no_such_module_for_shards")
        rows = shards.assignment(unittest.TestSuite([failed]))
        self.assertEqual(
            [(m, p) for m, p, _ in rows], [("no_such_module_for_shards", "rest")]
        )
        self.assertIn(
            __name__.rsplit(".", 1)[-1],
            {t.split(".", 1)[0] for t in self.parts["rest"]},
        )

    def test_ci_runs_every_part_on_every_os(self):
        workflow = (shards.ROOT / ".github/workflows/ci.yml").read_text("utf-8")
        verify = workflow.split("\n  verify:\n", 1)[1].split(
            "\n  bundle-native-bind:\n", 1
        )[0]

        def listed(key):
            found = re.search(rf"\n        {key}:\n((?:          - \S+\n)+)", verify)
            self.assertIsNotNone(found, f"the verify job has no matrix.{key} list")
            return re.findall(r"- (\S+)", found.group(1))

        # Every part on every OS: no part, OS or single job may drop out of the matrix.
        self.assertEqual(sorted(listed("part")), sorted([*shards.NAMES, "smoke"]))
        self.assertEqual(
            listed("os"), ["ubuntu-latest", "windows-latest", "macos-latest"]
        )
        self.assertNotRegex(verify, r"\n\s+(include|exclude):")
        steps = {
            "Run unit tests": (
                "python scripts/test_shards.py ${{ matrix.part }}",
                "matrix.part != 'smoke'",
            ),
            "Run replay tests on the supported host": (
                "python -m unittest discover -s replay_v0/tests -v",
                "matrix.part == 'smoke'",
            ),
            "Run deny-floor smoke matrix": (
                "python templates/hooks/smoke_test.py",
                "matrix.part == 'smoke'",
            ),
        }
        for name, (command, condition) in steps.items():
            with self.subTest(step=name):
                self.assertIn(
                    f"      - name: {name}\n        run: {command}\n        if: {condition}\n",
                    verify,
                )

    def test_an_unknown_part_is_refused(self):
        with self.assertRaises(ValueError):
            shards.part("everything", self.whole)


class UnitTests(unittest.TestCase):
    """A part split into processes: every test still runs once, and nothing ends quietly."""

    @classmethod
    def setUpClass(cls):
        cls.whole = shards.discover()

    def test_the_units_of_a_part_hold_exactly_its_tests(self):
        for name in shards.NAMES:
            with self.subTest(part=name):
                suite = shards.part(name, self.whole)
                units = shards.units(suite)
                loaded = []
                for unit, expected in units.items():
                    tests = ids(unittest.TestLoader().loadTestsFromName(unit))
                    self.assertEqual(len(tests), expected, unit)
                    loaded += tests
                self.assertEqual(sorted(loaded), sorted(ids(suite)))

    def test_the_slow_modules_exist_and_start_first_by_class(self):
        units = list(shards.units(shards.part("rest", self.whole)))
        split = [unit for unit in units if "." in unit]
        self.assertEqual(units[: len(split)], split)
        self.assertEqual(
            list(dict.fromkeys(unit.split(".")[0] for unit in split)),
            list(shards.BY_CLASS),
        )

    def run_units(self, sources):
        """(exit code, output) of `run_parallel` over throwaway modules, two at a time."""
        with tempfile.TemporaryDirectory() as folder:
            for name, body in sources.items():
                text = "import os, unittest\n\nclass T(unittest.TestCase):\n"
                text += textwrap.indent(textwrap.dedent(body), "    ")
                (Path(folder) / f"{name}.py").write_text(text, encoding="utf-8")
            counts = {name: body.count("def test") for name, body in sources.items()}
            out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
            suite = mock.Mock(**{"countTestCases.return_value": sum(counts.values())})
            with (
                mock.patch.dict(os.environ, {"PYTHONPATH": folder}),
                mock.patch.object(shards, "units", return_value=counts),
                redirect_stdout(out),
            ):
                os.environ.pop("PYTHONUNBUFFERED", None)  # print waits for the exit
                code = shards.run_parallel(suite, 2)
            out.flush()
            return code, out.buffer.getvalue().decode("utf-8", "replace")

    def test_passing_units_pass_and_show_their_own_output(self):
        code, output = self.run_units(
            {
                "shard_fake_a": "def test_one(self): print('from a')\n",
                "shard_fake_b": "@unittest.skip('why')\ndef test_two(self): pass\n",
            }
        )
        self.assertEqual(code, 0, output)
        self.assertIn("from a", output)
        self.assertIn("2 tests in 2 units on 2 processes", output)
        self.assertIn("OK (skipped=1)", output.splitlines()[-1])

    def test_a_module_that_skips_itself_or_prints_at_exit_still_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            source = "import unittest\nraise unittest.SkipTest('not here')\n"
            (Path(folder) / "test_shard_skips.py").write_text(source, encoding="utf-8")
            skipped = unittest.TestLoader().discover(folder, pattern="test_*.py")
        self.assertEqual(shards.units(skipped), {"test_shard_skips": 1})
        code, output = self.run_units(
            {
                "shard_fake_skips": "raise unittest.SkipTest('no')\ndef test_a(self): pass\n",
                "shard_fake_late": "def test_b(self):\n"
                "    import atexit; atexit.register(print, 'late')\n",
            }
        )
        self.assertEqual(code, 0, output)
        self.assertIn("late", output)
        self.assertIn("OK (skipped=1)", output.splitlines()[-1])

    def test_a_unit_that_fails_crashes_or_loads_short_fails_the_part(self):
        bad = {
            "shard_fake_fails": "def test_one(self): self.fail('no')\n",
            # a hard exit reports success to the shell and prints no unittest summary
            "shard_fake_exits": "def test_one(self): os._exit(0)\n",
            # discovery counted a test that the unit's own process does not have
            "shard_fake_short": "if False:\n    def test_one(self): pass\n",
            "shard_fake_broken": "raise ImportError('broken')\ndef test_one(self): pass\n",
        }
        for name, body in bad.items():
            with self.subTest(unit=name):
                code, output = self.run_units(
                    {name: body, "shard_fake_ok": "def test_ok(self): pass\n"}
                )
                self.assertEqual(code, 1, output)
                self.assertTrue(output.rstrip().endswith(f"FAILED {name}"), output)


if __name__ == "__main__":
    unittest.main()
