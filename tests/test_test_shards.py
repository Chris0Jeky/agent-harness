"""scripts/test_shards.py: the CI parts together run every discovered test exactly once."""

import importlib.util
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
        cls.whole = shards.discover()
        cls.parts = {name: ids(shards.part(name, cls.whole)) for name in shards.NAMES}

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

    def test_an_unknown_part_is_refused(self):
        with self.assertRaises(ValueError):
            shards.part("everything", self.whole)


if __name__ == "__main__":
    unittest.main()
