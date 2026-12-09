"""OCPI roaming partner profiles in the database (F7-11, migration 0018). Inputs are synthetic placeholders.

The credentials guard runs without a database; the storage part runs when EV_DB_URL is set (CI)."""
import os
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.roaming import partners as rp  # noqa: E402

try:
    import psycopg
    from evplatform.db import migrate as mg
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")

BASE = "https://partner.example/ocpi/2.3.0"
VERSIONS = [{"version": "2.3.0", "url": "https://partner.example/ocpi/versions/2.3.0"}]


def details(*modules):
    return {"version": "2.3.0", "endpoints": [{"identifier": m, "role": r, "url": f"{BASE}/{m}/{r.lower()}"}
                                              for m, r in modules]}


class Guard(unittest.TestCase):
    def test_credentials_are_refused(self):
        self.assertEqual(rp._secrets({"details": {"token": "x"}}), ["details.token"])
        self.assertEqual(rp._secrets({"u": "https://p.example/x?api_key=1&a=2"}), ["u?api_key"])
        self.assertEqual(rp._secrets({"versions": VERSIONS, "details": details(("credentials", "SENDER"))}), [])

    def test_input_errors_need_no_database(self):
        for kw, text in (({"actor": ""}, "actor"), ({"key": "Bad Key"}, "key"), ({"version": "2.1.1"}, "unknown OCPI"),
                         ({"versions": None, "details": None}, "give the Versions"),
                         ({"details": {"token": "t"}}, "credentials")):
            args = {"key": "p", "name": "P", "version": "2.3.0", "versions": VERSIONS, "details": None, "actor": "me"}
            args.update(kw)
            with self.assertRaises(rp.PartnerError) as cm:
                rp.import_profile(None, **args)
            self.assertIn(text, str(cm.exception))


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Storage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evp_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_import_unchanged_changes_and_list(self):
        with psycopg.connect(self.url, autocommit=True) as c:
            first = rp.import_profile(c, "acme", "Acme roaming", "2.3.0", VERSIONS,
                                      details(("locations", "SENDER")), ["CPO"], [], "tester")
            self.assertEqual(first["status"], "STORED")
            self.assertGreaterEqual(first["findings"], 1)              # no credentials endpoint
            again = rp.import_profile(c, "acme", "Acme roaming", "2.3.0", VERSIONS,
                                      details(("locations", "SENDER")), ["cpo"], [], "tester")
            self.assertEqual(again, {"status": "UNCHANGED", "profile_id": first["profile_id"],
                                     "findings": first["findings"]})
            second = rp.import_profile(c, "acme", "Acme roaming", "2.3.0", VERSIONS,
                                       details(("credentials", "SENDER"), ("credentials", "RECEIVER"),
                                               ("locations", "SENDER")), ["CPO"], [], "tester")
            self.assertEqual(second["status"], "STORED")
            p = rp.profile(c, "acme")
            self.assertEqual(p["profile_id"], second["profile_id"])
            self.assertEqual(p["roles"], ["CPO"])
            self.assertEqual(len(p["history"]), 2)
            self.assertEqual(p["changes"]["endpoints_added"], ["credentials RECEIVER", "credentials SENDER"])
            self.assertIn("credentials_missing:details.endpoints", p["changes"]["findings_gone"])
            self.assertTrue(all(t["offered"] is False for t in p["typical_interfaces_not_offered"]))
            self.assertIn("unknown roaming partner", rp.profile(c, "nobody")["error"])
            listed = rp.partners(c)
            self.assertEqual([x["partner"] for x in listed], ["acme"])
            self.assertEqual(listed[0]["ocpi_version"], "2.3.0")
            n = c.execute("SELECT count(*) FROM architecture.roaming_partner_profiles").fetchone()[0]
            self.assertEqual(n, 2)


if __name__ == "__main__":
    unittest.main()
