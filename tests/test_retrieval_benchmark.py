"""Tests of the retrieval benchmark (evplatform/knowledge/benchmark.py). The database arm runs in CI and prints its numbers."""
import json
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.knowledge import benchmark as bm  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")


class TestMetrics(unittest.TestCase):
    def test_rank_of(self):
        self.assertEqual(bm.rank_of(["a/x.yaml", "knowledge/b/y.yaml"], ["b/y.yaml"]), 2)
        self.assertIsNone(bm.rank_of(["a/x.yaml"], ["b/y.yaml"]))

    def test_evaluate(self):
        qs = [{"id": "1", "lang": "en", "q": "a", "expect": ["a.yaml"]}, {"id": "2", "lang": "pl", "q": "b", "expect": ["b.yaml"]}]
        res = bm.evaluate(lambda q, k: ["x.yaml", "a.yaml"] if q == "a" else ["z.yaml"], qs, 5)
        self.assertEqual(res["all"]["recall@5"], 0.5)
        self.assertEqual(res["all"]["mrr"], 0.25)
        self.assertEqual(res["misses"], ["2"])

    def test_ndcg(self):
        self.assertEqual(bm.ndcg(["a.yaml", "b.yaml"], ["a.yaml", "b.yaml"], 5), 1.0)
        self.assertEqual(bm.ndcg(["x.yaml"], ["a.yaml"], 5), 0.0)
        self.assertEqual(bm.ndcg(["a.yaml", "a.yaml"], ["a.yaml", "b.yaml"], 5),
                         bm.ndcg(["a.yaml", "z.yaml"], ["a.yaml", "b.yaml"], 5))   # one file counts once

    def test_held_out_questions_point_at_existing_files(self):
        qs = bm.load_questions(bm.HELD_OUT)
        self.assertGreaterEqual(len(qs), 20)
        self.assertFalse({q["id"] for q in qs} & {q["id"] for q in bm.load_questions()})
        for q in qs:
            self.assertTrue(all((ROOT / e).is_file() for e in q["expect"]), q["id"])

    def test_questions_point_at_existing_files(self):
        qs = bm.load_questions()
        self.assertGreaterEqual(len(qs), 20)
        self.assertEqual({q["lang"] for q in qs}, {"en", "pl"})
        for q in qs:
            self.assertTrue(any((ROOT / e).is_file() for e in q["expect"]), q["id"])


class TestBaseline(unittest.TestCase):
    def base(self):
        ids = {name: bm.question_ids(path) for name, path in bm.SETS.items()}
        arm = {"all": {"recall@5": 0.8, "mrr": 0.7, "ndcg@5": 0.6}, "misses": ["q1"]}
        return {"questions": ids, **{name: {"database": json.loads(json.dumps(arm))} for name in bm.SETS}}

    def test_no_change_no_problem(self):
        self.assertEqual(bm.regressions(self.base(), self.base()), [])

    def test_a_drop_and_a_lost_question_are_reported(self):
        now = self.base()
        now["tuning"]["database"]["all"]["mrr"] = 0.6
        now["tuning"]["database"]["misses"] = ["q1", "q7"]
        problems = bm.regressions(now, self.base())
        self.assertEqual(len(problems), 2)
        self.assertIn("mrr 0.6 < baseline 0.7", problems[0])
        self.assertIn("q7", problems[1])

    def test_small_noise_and_improvements_pass(self):
        now = self.base()
        now["held_out"]["database"]["all"]["ndcg@5"] = 0.59                       # within the tolerance
        now["held_out"]["database"]["all"]["recall@5"] = 0.9
        now["held_out"]["database"]["misses"] = []
        self.assertEqual(bm.regressions(now, self.base()), [])

    def test_a_changed_question_set_is_reported_not_compared(self):
        now = self.base()
        now["questions"]["tuning"] = now["questions"]["tuning"] + ["new"]
        self.assertIn("question set differs", bm.regressions(now, self.base())[0])

    def test_the_committed_baseline_matches_the_question_sets(self):
        b = json.loads(bm.BASELINE.read_text(encoding="utf-8"))
        self.assertEqual(b["questions"], {name: bm.question_ids(path) for name, path in bm.SETS.items()})
        self.assertEqual(set(b["tuning"]), {"files", "database"})


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestArms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_both_arms_run_and_the_numbers_are_printed(self):
        qs = bm.load_questions()
        files = bm.evaluate(bm.files_arm(), qs, 5)
        db = bm.evaluate(bm.database_arm(self.url), qs, 5)
        print("\nBENCHMARK files   ", files)
        print("BENCHMARK database", db)
        self.assertGreater(db["all"]["recall@5"], 0.2)

    def test_no_regression_against_the_baseline(self):
        """Plan F9-05: a change of the parser, the ranking or the import may not lower recall, MRR or nDCG on either
        question set, and may not lose a question that was found. An intended change rewrites the baseline."""
        now = bm.measure({"files": bm.files_arm(), "database": bm.database_arm(self.url)})
        self.assertEqual(bm.regressions(now, json.loads(bm.BASELINE.read_text(encoding="utf-8"))), [])

    def test_config_arms(self):
        qs = bm.load_questions()
        simple = bm.config_arm(self.url, "simple")
        db = bm.database_arm(self.url)
        base = bm.evaluate(simple, qs, 5)                  # text search only, without the name ranking of F4-06
        full = bm.evaluate(db, qs, 5)
        print("BENCHMARK fts:simple", base["all"])
        self.assertGreaterEqual(full["all"]["recall@5"], base["all"]["recall@5"])
        for c in ("english", "simple+english"):
            res = bm.evaluate(bm.config_arm(self.url, c), qs, 5)
            print(f"BENCHMARK fts:{c}", res["all"])
            self.assertIn("recall@5", res["all"])
        self.assertIn("Execution Time", bm.explain(simple, "remote start of a transaction"))


if __name__ == "__main__":
    unittest.main()
