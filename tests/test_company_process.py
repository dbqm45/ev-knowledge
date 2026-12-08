"""Tests of company process definitions, the comparison with reference processes and the process library
(evplatform/process, plan F6-01 and F6-03). The library part runs when EV_DB_URL is set (CI)."""
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb_model  # noqa: E402
import ev_process_fsm  # noqa: E402
from evplatform.process import compare as cmp  # noqa: E402
from evplatform.process import definition as pdef  # noqa: E402

try:
    import psycopg
    from evplatform.db import importer as imp
    from evplatform.db import migrate as mg
    from evplatform.process import library as lib
    HAVE_PSYCOPG = True
except ImportError:  # pragma: no cover
    HAVE_PSYCOPG = False
DB_URL = os.environ.get("EV_DB_URL")
MODEL = ev_kb_model.load_model(ROOT)


def reference(pid="cold-boot"):
    return pdef.of_reference(MODEL["processes"][pid])


def exported(pid="cold-boot"):
    return ev_process_fsm.cmd_process_automaton(pid, root=ROOT)["mermaid"]


class Definitions(unittest.TestCase):
    def test_mermaid(self):
        g = pdef.from_mermaid("""%% a company boot
stateDiagram-v2
    direction LR
    state "Power on" as on
    boot : Send BootNotification
    note right of boot : a one-line note
    note left of on
        a note block
    end note
    [*] --> on
    on --> boot : always
    boot --> [*]
""")
        self.assertEqual(g["steps"]["on"]["name"], "Power on")
        self.assertEqual(g["steps"]["boot"]["name"], "Send BootNotification")
        self.assertEqual(g["transitions"], sorted([(pdef.START, "on"), ("on", "boot"), ("boot", pdef.END)]))

    def test_refused_constructs_name_the_line(self):
        for text, word in (("stateDiagram-v2\n[*] --> a\nstate a {\n}", "composite"),
                           ("stateDiagram-v2\n[*] --> a\nstate c <<choice>>", "choice"),
                           ("flowchart LR\nA --> B", "starts with"),
                           ("stateDiagram-v2\na --> b", "no start"),
                           ("stateDiagram-v2\n[*] --> a\na ==> b", "line 3")):
            with self.assertRaisesRegex(pdef.DefinitionError, word):
                pdef.from_mermaid(text)

    def test_yaml_needs_steps_and_variants(self):
        with self.assertRaisesRegex(pdef.DefinitionError, "variants"):
            pdef.from_yaml("steps: [{id: a}]")
        with self.assertRaisesRegex(pdef.DefinitionError, "unknown step"):
            pdef.from_yaml("steps: [{id: a}]\nvariants: [{id: v, sequence: [a, b]}]")
        with self.assertRaisesRegex(pdef.DefinitionError, "twice"):
            pdef.from_yaml("steps: [{id: a}, {id: a}]\nvariants: [{id: v, sequence: [a]}]")

    def test_every_reference_process_survives_a_mermaid_round_trip(self):
        for pid in MODEL["processes"]:
            r = cmp.compare(pdef.from_mermaid(exported(pid)), reference(pid))
            self.assertEqual(r["verdict"], "same_structure", pid)


class Compare(unittest.TestCase):
    def test_missing_extra_and_reordered_steps(self):
        ref = reference()
        text = exported()
        # drop the certificate check, add a company step, swap the first two steps of the accepted path
        lines = [ln for ln in text.splitlines() if "certificate_serial_check" not in ln]
        text = "\n".join(lines) + "\n    state \"Log to SIEM\" as siem\n    heartbeat --> siem\n    siem --> [*]\n" \
               "    boot_notification --> power_up\n"
        r = cmp.compare(pdef.from_mermaid(text), ref)
        self.assertEqual(r["verdict"], "differs")
        self.assertEqual([s["step"] for s in r["missing_steps"]], ["certificate-serial-check"])
        self.assertTrue(r["missing_steps"][0]["sources"])                       # the reference cites its sources
        self.assertEqual([s["step"] for s in r["extra_steps"]], ["siem"])
        conflicts = [(c["reference_from"], c["reference_to"]) for c in r["order_conflicts"]]
        self.assertIn(("boot-notification", "power-up"), conflicts)
        self.assertEqual(r["classification"], "proposal")

    def test_unreachable_and_dead_end_steps(self):
        text = "stateDiagram-v2\n[*] --> power_up\npower_up --> boot_notification\nboot_notification --> [*]\n" \
               "orphan --> boot_notification\nboot_notification --> stuck\n"
        r = cmp.compare(pdef.from_mermaid(text), reference())
        self.assertEqual(r["unreachable_steps"], ["orphan"])
        self.assertEqual(r["steps_without_end"], ["stuck"])

    def test_matching_by_name_and_by_messages(self):
        ref = {"id": "r", "steps": {"a": {"name": "Send boot", "messages": ["m1"]}, "b": {"name": "Beat", "messages": ["m2"]}},
               "transitions": [(pdef.START, "a"), ("a", "b"), ("b", pdef.END)]}
        company = {"steps": {"x": {"name": "send  BOOT", "messages": []}, "y": {"name": "Other", "messages": ["m2"]}},
                   "transitions": [(pdef.START, "x"), ("x", "y"), ("y", pdef.END)]}
        r = cmp.compare(company, ref)
        self.assertEqual(r["matched"], [{"company": "x", "reference": "a"}, {"company": "y", "reference": "b"}])
        self.assertEqual(r["verdict"], "same_structure")


@unittest.skipUnless(HAVE_PSYCOPG and DB_URL, "needs psycopg and EV_DB_URL")
class Library(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, _ = DB_URL.rpartition("/")
        cls.name = "evi_" + uuid.uuid4().hex[:12]
        cls.url = base + "/" + cls.name
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{cls.name}"')
        mg.migrate(cls.url)
        imp.import_knowledge(cls.url, ROOT, keep=2)
        with psycopg.connect(cls.url, autocommit=True) as c:
            cls.domain = c.execute("SELECT key FROM taxonomy.domains ORDER BY key LIMIT 1").fetchone()[0]
            uid = str(uuid.uuid4())
            c.execute("INSERT INTO iam.users (id, external_id) VALUES (%s, 'expert@test')", (uid,))
            c.execute("INSERT INTO iam.user_roles (user_id, role_id) SELECT %s, id FROM iam.roles WHERE name = 'reviewer'", (uid,))

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{cls.name}" WITH (FORCE)')

    def test_versions_statuses_and_comparison(self):
        with psycopg.connect(self.url, autocommit=True) as c:
            v1 = lib.import_version(c, "acme-boot", "ACME boot", self.domain, exported(), "mermaid", "author@test")
            self.assertEqual((v1["status"], v1["version"]), ("DRAFT", 1))
            same = lib.import_version(c, "acme-boot", "ACME boot", self.domain, exported() + "\n%% comment", "mermaid", "a@test")
            self.assertEqual((same["status"], same["version_id"]), ("UNCHANGED", v1["version_id"]))
            changed = exported().replace("    state \"Heartbeat and normal operation\" as heartbeat\n", "")
            changed += "\n    heartbeat --> siem\n    siem --> [*]"
            v2 = lib.import_version(c, "acme-boot", "ACME boot", self.domain, changed, "mermaid", "author@test")
            self.assertEqual(v2["version"], 2)

            with self.assertRaisesRegex(lib.LibraryError, "not allowed"):
                lib.set_status(c, v1["version_id"], "approved", "expert@test")          # draft -> approved skips review
            lib.set_status(c, v1["version_id"], "review", "author@test")
            with self.assertRaisesRegex(lib.LibraryError, "reviewer"):
                lib.set_status(c, v1["version_id"], "approved", "author@test")
            lib.set_status(c, v1["version_id"], "approved", "expert@test")
            lib.set_status(c, v2["version_id"], "review", "author@test")
            res = lib.set_status(c, v2["version_id"], "approved", "expert@test")
            self.assertEqual(res["retired"], [v1["version_id"]])                       # one approved version at a time
            with self.assertRaisesRegex(lib.LibraryError, "not allowed"):
                lib.set_status(c, v1["version_id"], "approved", "expert@test")         # retired is final
            vs = lib.versions(c, "acme-boot")
            self.assertEqual([(v["version"], v["status"]) for v in vs], [(2, "approved"), (1, "retired")])
            self.assertIsNotNone(vs[1]["valid_to"])

            r1 = lib.compare_with_reference(c, v1["version_id"], "cold-boot")
            self.assertEqual(r1["verdict"], "same_structure")
            r2 = lib.compare_with_reference(c, v2["version_id"], "cold-boot")
            self.assertEqual([s["step"] for s in r2["extra_steps"]], ["siem"])

    def test_refusals(self):
        with psycopg.connect(self.url, autocommit=True) as c:
            with self.assertRaisesRegex(lib.LibraryError, "domain"):
                lib.import_version(c, "acme-x", "X", "NO-DOMAIN", exported(), "mermaid", "a@test")
            with self.assertRaisesRegex(lib.LibraryError, "actor"):
                lib.import_version(c, "acme-x", "X", self.domain, exported(), "mermaid", " ")
            with self.assertRaises(pdef.DefinitionError):
                lib.import_version(c, "acme-x", "X", self.domain, "flowchart LR", "mermaid", "a@test")
            pid = str(uuid.uuid4())
            c.execute("INSERT INTO process.processes (id, stable_key, name, domain, scope) VALUES (%s, 'ref-x', 'R', %s, "
                      "'reference')", (pid, self.domain))
            with self.assertRaisesRegex(lib.LibraryError, "reference process"):
                lib.import_version(c, "ref-x", "R", self.domain, exported(), "mermaid", "a@test")


if __name__ == "__main__":
    unittest.main()
