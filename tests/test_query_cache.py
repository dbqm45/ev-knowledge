"""Query cache invalidated by a change of source version (plan F4-10). The database part runs when EV_DB_URL is set."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from evplatform.knowledge import cache as kc  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.knowledge import search as ks
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")


class FakeConn:
    """Answers the fingerprint query with whatever `fp` holds."""
    def __init__(self):
        self.fp = ("build-1", "v1")

    def execute(self, sql, *args):
        assert sql == kc.FINGERPRINT_SQL
        fp = self.fp
        return type("R", (), {"fetchone": lambda self: fp})()


class TestPure(unittest.TestCase):
    def setUp(self):
        self.now = [0.0]
        self.cache = kc.QueryCache(max_entries=3, ttl=60, clock=lambda: self.now[0])
        self.conn = FakeConn()
        self.calls = 0

    def compute(self):
        self.calls += 1
        return {"hits": [{"key": f"k{self.calls}"}]}

    def get(self, args=None):
        return self.cache.get_or_compute(self.conn, "ev_search", args or {"terms": ["boot"]}, self.compute)

    def test_second_call_is_a_hit_with_the_same_result(self):
        first, second = self.get(), self.get()
        self.assertEqual(first["cache"]["status"], "miss")
        self.assertEqual(second["cache"]["status"], "hit")
        self.assertEqual(first["hits"], second["hits"])
        self.assertEqual(self.calls, 1)

    def test_a_new_source_version_or_build_invalidates(self):
        self.get()
        self.conn.fp = ("build-1", "v2")  # a source version was added or changed status
        self.assertEqual(self.get()["cache"]["status"], "miss")
        self.conn.fp = ("build-2", "v2")  # a new index build
        self.assertEqual(self.get()["cache"]["status"], "miss")
        self.assertEqual(self.calls, 3)
        self.assertEqual(len(self.cache), 1, "entries of an older fingerprint are dropped")

    def test_other_arguments_are_other_entries(self):
        self.get({"terms": ["boot"], "version": "1.6"})
        self.assertEqual(self.get({"terms": ["boot"], "version": "2.0.1"})["cache"]["status"], "miss")

    def test_time_limit_and_size_bound(self):
        self.get()
        self.now[0] = 61
        self.assertEqual(self.get()["cache"]["status"], "miss")
        for i in range(5):
            self.get({"terms": [str(i)]})
        self.assertLessEqual(len(self.cache), 3)

    def test_errors_are_not_stored_and_hits_are_copies(self):
        self.cache.get_or_compute(self.conn, "x", {}, lambda: {"error": "bad"})
        self.assertEqual(len(self.cache), 0)
        r = self.get()
        r["hits"].append("mutated")
        self.assertEqual(len(self.get()["hits"]), 1)

    def test_switch(self):
        os.environ["EV_SEARCH_CACHE"] = "0"
        try:
            self.assertFalse(kc.enabled())
        finally:
            del os.environ["EV_SEARCH_CACHE"]
        self.assertTrue(kc.enabled())


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class TestDatabase(unittest.TestCase):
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

    def test_source_version_change_invalidates_a_cached_search(self):
        cache = kc.QueryCache()
        with psycopg.connect(self.url, autocommit=True) as c:
            def get():
                return cache.get_or_compute(c, "ev_search", {"terms": ["bootnotification"]},
                                            lambda: ks.search(c, "BootNotification"))
            first = get()
            self.assertTrue(first["hits"])
            self.assertEqual(get()["cache"]["status"], "hit")
            src = c.execute("SELECT id FROM source.sources ORDER BY source_key LIMIT 1").fetchone()[0]
            vid = uuid.uuid4()
            c.execute("INSERT INTO source.source_versions (id, source_id, fetched_at, hash_kind, content_hash, status) "
                      "VALUES (%s, %s, now(), 'bytes', %s, 'candidate')", (vid, src, "0" * 64))
            self.assertEqual(get()["cache"]["status"], "miss")
            self.assertEqual(get()["cache"]["status"], "hit")
            c.execute("UPDATE source.source_versions SET status = 'verified' WHERE id = %s", (vid,))
            third = get()
            self.assertEqual(third["cache"]["status"], "miss")
            self.assertEqual(first["hits"], third["hits"])


if __name__ == "__main__":
    unittest.main()
