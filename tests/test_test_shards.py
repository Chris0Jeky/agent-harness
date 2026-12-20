"""scripts/test_shards.py: the CI parts together run every discovered test exactly once."""

import importlib.util
import re
from pathlib import Path
import unittest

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


if __name__ == "__main__":
    unittest.main()
