"""Tests of evplatform/roaming/ocpi.py (F7-11): OCPI module matrix and partner profile check."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from evplatform.roaming import ocpi  # noqa: E402

CPO_221 = {"version": "2.2.1", "endpoints": [
    {"identifier": "credentials", "role": "SENDER", "url": "https://cpo.example/ocpi/2.2.1/credentials"},
    {"identifier": "locations", "role": "SENDER", "url": "https://cpo.example/ocpi/2.2.1/locations"},
    {"identifier": "tokens", "role": "RECEIVER", "url": "https://cpo.example/ocpi/2.2.1/tokens"}]}
VERSIONS = [{"version": "2.1.1", "url": "https://cpo.example/ocpi/2.1.1"},
            {"version": "2.2.1", "url": "https://cpo.example/ocpi/2.2.1"}]


def rules(result):
    return sorted(f["rule"] for f in result["findings"])


class Matrix(unittest.TestCase):
    def test_versions_and_payments(self):
        m221, m230 = ocpi.matrix("2.2.1"), ocpi.matrix("2.3.0")
        self.assertEqual(len(m221["modules"]), 9)
        self.assertEqual(len(m230["modules"]), 10)
        pay = next(r for r in m230["modules"] if r["module"] == "payments")
        self.assertEqual((pay["data_owner"], pay["source"]), ("PTP", "[OCPI230 §16]"))
        self.assertEqual([i["role"] for i in pay["interfaces"]], ["RECEIVER", "SENDER"])
        self.assertTrue(m230["discrepancies"])                 # the ModuleID table omits payments
        self.assertEqual(m221["discrepancies"], [])
        self.assertEqual(ocpi.compare_matrix()["added"], ["payments"])
        self.assertIn("error", ocpi.matrix("2.1.1"))

    def test_credentials_is_required_and_role_free(self):
        cred = next(r for r in ocpi.matrix("2.2.1")["modules"] if r["module"] == "credentials")
        self.assertEqual((cred["required"], cred["interfaces"]), (True, []))

    def test_tokens_receiver_is_typically_the_cpo(self):
        tok = next(r for r in ocpi.matrix("2.3.0")["modules"] if r["module"] == "tokens")
        self.assertIn({"role": "RECEIVER", "typically_implemented_by": "CPO", "source": "[OCPI230 §12.2.1]"},
                      tok["interfaces"])


class Partner(unittest.TestCase):
    def test_clean_partner(self):
        r = ocpi.check_partner("2.2.1", VERSIONS, CPO_221, ["CPO"])
        self.assertEqual(r["findings"], [])
        offered = {(x["module"], x["role"]): x["offered"] for x in r["typical_interfaces"]}
        self.assertTrue(offered[("locations", "SENDER")])
        self.assertFalse(offered[("cdrs", "SENDER")])          # listed, not a finding: "typically"

    def test_defects(self):
        details = {"version": "2.2", "endpoints": [
            {"identifier": "locations", "role": "BOTH", "url": "u"},
            {"identifier": "locations", "role": "BOTH", "url": "u"},
            {"identifier": "payments", "role": "SENDER"}]}
        r = ocpi.check_partner("2.2.1", [{"version": "2.2", "url": "u"}, {"version": "9"}], details)
        self.assertEqual(rules(r), ["credentials_missing", "details_version", "endpoint_duplicate", "endpoint_field",
                                    "endpoint_module", "endpoint_role", "endpoint_role", "version_deprecated",
                                    "version_field", "version_missing", "version_unknown"])
        module = next(f for f in r["findings"] if f["rule"] == "endpoint_module")
        self.assertIn("module of OCPI 2.3.0", module["what"])
        self.assertEqual(module["source"], "[OCPI221 §6.2.5.1]")

    def test_payments_is_a_230_module_and_custom_modules_need_an_agreement(self):
        details = {"version": "2.3.0", "endpoints": CPO_221["endpoints"] + [
            {"identifier": "payments", "role": "RECEIVER", "url": "u"},
            {"identifier": "nltnm-tokens", "role": "SENDER", "url": "u"}]}
        r = ocpi.check_partner("2.3.0", None, details)
        self.assertEqual(rules(r), ["endpoint_module"])
        self.assertNotIn("prefix", r["findings"][0]["what"])   # the custom id already has a prefix
        self.assertEqual(ocpi.check_partner("2.3.0", None, details, custom_agreed=["nltnm-tokens"])["findings"], [])

    def test_hub_role(self):
        r = ocpi.check_partner("2.2.1", None, CPO_221, ["Hub"])
        self.assertEqual([(x["module"], x["role"]) for x in r["typical_interfaces"]], [("hubclientinfo", "SENDER")])


EP = [{"identifier": "tokens", "role": "RECEIVER", "url": "https://cpo.example/ocpi/2.3.0/tokens"},
      {"identifier": "commands", "role": "RECEIVER", "url": "https://cpo.example/ocpi/2.3.0/commands"},
      {"identifier": "cdrs", "role": "RECEIVER", "url": "https://msp.example/ocpi/2.3.0/cdrs"},
      {"identifier": "credentials", "role": "SENDER", "url": "https://cpo.example/ocpi/2.3.0/credentials"}]
OK = {"status_code": 1000, "status_message": "Success", "timestamp": "2026-12-09T10:00:00Z"}
TOKEN = {"country_code": "NL", "party_id": "TNM", "uid": "123", "type": "RFID", "contract_id": "C1", "issuer": "I",
         "valid": True, "whitelist": "ALLOWED", "last_updated": "2026-12-09T10:00:00Z"}
TOKEN_URL = "https://cpo.example/ocpi/2.3.0/tokens/NL/TNM/123"


def ex_rules(records, endpoints=EP):
    from evplatform.roaming import exchange
    return sorted(f["rule"] for f in exchange.audit_exchange(records, endpoints)["findings"])


class Exchange(unittest.TestCase):
    def test_clean_exchange(self):
        start = {"response_url": "https://msp.example/cb/1", "token": TOKEN, "location_id": "L1"}
        records = [
            {"method": "PUT", "url": TOKEN_URL, "request": TOKEN, "status": 200, "response": OK,
             "headers": {"Content-Type": "application/json"}},
            {"method": "PATCH", "url": TOKEN_URL, "request": {"valid": False, "last_updated": "2026-12-09T11:00:00Z"},
             "status": 200, "response": OK},
            {"method": "POST", "url": "https://cpo.example/ocpi/2.3.0/commands/START_SESSION", "request": start,
             "status": 200, "response": dict(OK, data={"result": "ACCEPTED", "timeout": 30})},
            {"method": "POST", "url": "https://msp.example/cb/1", "request": {"result": "ACCEPTED"}, "status": 200,
             "response": OK},
            {"method": "GET", "url": TOKEN_URL + "x", "status": 404, "response": dict(OK, status_code=2004)}]
        self.assertEqual(ex_rules(records), [])

    def test_method_envelope_and_status(self):
        records = [{"method": "DELETE", "url": TOKEN_URL, "status": 200, "response": OK},
                   {"method": "PUT", "url": TOKEN_URL, "request": TOKEN, "status": 200,
                    "response": {"status_code": 200}},
                   {"method": "GET", "url": TOKEN_URL, "status": 200, "response": dict(OK, status_code=2042)},
                   {"method": "GET", "url": TOKEN_URL, "status": 200, "response": dict(OK, status_code=1901)},
                   {"method": "PUT", "url": TOKEN_URL, "request": TOKEN, "status": 500,
                    "response": dict(OK, status_code=1000)},
                   {"method": "PUT", "url": TOKEN_URL, "request": TOKEN, "status": 400,
                    "response": dict(OK, status_code=2001)}]
        self.assertEqual(ex_rules(records), ["ocpi_envelope", "ocpi_envelope", "ocpi_http_status", "ocpi_http_status",
                                             "ocpi_method", "ocpi_status_code", "ocpi_status_code"])

    def test_bodies(self):
        partial = dict(TOKEN)
        del partial["issuer"]
        records = [{"method": "PUT", "url": TOKEN_URL, "request": partial, "status": 200, "response": OK,
                    "headers": {"content-type": "text/plain"}},
                   {"method": "PATCH", "url": TOKEN_URL, "request": {"valid": False}, "status": 200, "response": OK},
                   {"method": "POST", "url": "https://msp.example/ocpi/2.3.0/cdrs", "request": {"id": "c1"},
                    "status": 201, "response": OK},
                   {"method": "POST", "url": "https://cpo.example/ocpi/2.3.0/commands/STOP_SESSION",
                    "request": {"response_url": "https://msp.example/cb/2", "session_id": "s1"}, "status": 200,
                    "response": dict(OK, data={"result": "ACCEPTED"})},
                   {"method": "POST", "url": "https://msp.example/cb/2", "request": {}, "status": 200, "response": OK}]
        from evplatform.roaming import exchange
        r = exchange.audit_exchange(records, EP)
        self.assertEqual(sorted(f["rule"] for f in r["findings"]),
                         ["ocpi_content_type", "ocpi_patch_last_updated", "ocpi_required", "ocpi_required",
                          "ocpi_required", "ocpi_required"])
        tags = {f["source"] for f in r["findings"]}
        self.assertTrue({"[OCPI230 §4.1.4]", "[OCPI230 §12.2.1.3]", "[OCPI230 §12.2.1.2]",
                         "[OCPI230 §13.3.3]"} <= tags)
        self.assertNotIn("TNM", str(r["findings"]))            # no payload values in the findings

    def test_without_endpoints_only_the_envelope_is_checked(self):
        records = [{"method": "DELETE", "url": TOKEN_URL, "status": 200, "response": {"status_code": 1000}}]
        from evplatform.roaming import exchange
        r = exchange.audit_exchange(records)
        self.assertEqual(([f["rule"] for f in r["findings"]], r["unrouted"]), (["ocpi_envelope"], 1))


CDR_EP = [{"identifier": "cdrs", "role": "RECEIVER", "url": "https://msp.example/ocpi/2.3.0/cdrs"}]


def cdr(**kw):
    c = {"id": "CDR1", "start_date_time": "2026-12-09T10:00:00Z", "end_date_time": "2026-12-09T11:00:00Z",
         "total_energy": 5.0, "charging_periods": [{"start_date_time": "2026-12-09T10:00:00Z",
                                                    "dimensions": [{"type": "ENERGY", "volume": 5.0}]}]}
    c.update(kw)
    return [{"method": "POST", "url": "https://msp.example/ocpi/2.3.0/cdrs", "request": c, "status": 201}]


def tev(mid, event, seq, ts, wh):
    return [{"frame": [2, mid, "TransactionEvent", {
        "eventType": event, "seqNo": seq, "timestamp": ts, "triggerReason": "Authorized",
        "transactionInfo": {"transactionId": "T1"}, "meterValue": [{"timestamp": ts, "sampledValue": [{"value": wh}]}]}]},
        {"frame": [3, mid, {}]}]


TRACE = tev("a", "Started", 0, "2026-12-09T10:05:00Z", 1000) + tev("b", "Ended", 1, "2026-12-09T10:50:00Z", 6000)
LINK = [{"transaction_id": "T1", "cdr_id": "CDR1"}]


class Reconcile(unittest.TestCase):
    def run_(self, records, trace=TRACE, protocol="ocpp-2.0.1", tol=(10, 60)):
        from evplatform.roaming import reconcile
        return reconcile.reconcile(records, CDR_EP, trace, protocol, LINK, *tol)

    def test_consistent(self):
        r = self.run_(cdr())
        self.assertEqual((r["findings"], r["linked"]), ([], 1))

    def test_cdr_rules_from_the_source(self):
        bad = cdr(id="X" * 37, charging_periods=[{"start_date_time": "2026-12-09T10:00:00Z",
                                                   "dimensions": [{"type": "ENERGY", "volume": 5.0},
                                                                  {"type": "STATE_OF_CHARGE", "volume": 80}]}])
        r = self.run_(bad)
        self.assertEqual(sorted((f["rule"], f["source"], f["confidence"]) for f in r["findings"]),
                         [("cdr_id_length", "[OCPI230 §10.3.1]", 0.9),
                          ("cdr_session_dimension", "[OCPI230 §10.4.3]", 0.9)])
        self.assertEqual(self.run_(cdr(id="X" * 37, credit=True, credit_reference_id="CDR0"))["findings"], [])

    def test_derived_rules_need_a_tolerance(self):
        off = cdr(total_energy=7.0, start_date_time="2026-12-09T10:20:00Z")
        r = self.run_(off)
        self.assertEqual(sorted(f["rule"] for f in r["findings"]),
                         ["cdr_energy_meter", "cdr_energy_periods", "cdr_time_window"])
        self.assertTrue(all(f["confidence"] == 0.5 and "Wniosek" in f["what"] for f in r["findings"]))
        r = self.run_(off, tol=(None, None))
        self.assertEqual((r["findings"], len(r["not_checked"])), ([], 2))

    def test_ocpp_16(self):
        trace = [{"frame": [2, "s", "StartTransaction", {"connectorId": 1, "idTag": "T", "meterStart": 1000,
                                                         "timestamp": "2026-12-09T10:05:00Z"}]},
                 {"frame": [3, "s", {"idTagInfo": {"status": "Accepted"}, "transactionId": "T1"}]},
                 {"frame": [2, "e", "StopTransaction", {"meterStop": 6000, "timestamp": "2026-12-09T10:50:00Z",
                                                        "transactionId": "T1"}]},
                 {"frame": [3, "e", {}]}]
        self.assertEqual(self.run_(cdr(), trace, "ocpp-1.6")["findings"], [])
        found = self.run_(cdr(total_energy=4.0, charging_periods=[]), trace, "ocpp-1.6")["findings"]
        self.assertEqual([f["rule"] for f in found], ["cdr_energy_meter"])


class Version221(unittest.TestCase):
    def test_messages_in_the_base(self):
        from evplatform.audit import rules
        msgs = {k for k in rules._model(rules.ROOT)["messages"] if k.startswith("ocpi-2.2.1/")}
        self.assertEqual(len(msgs), 41)                       # 40 new plus PutTariff; no Payments module in 2.2.1
        cred = rules._model(rules.ROOT)["messages"]["ocpi-2.2.1/PostCredentials"]
        self.assertNotIn("hub_party_id", {f["name"] for f in cred["fields"]})
        self.assertTrue(all(t.startswith("[OCPI221 ") for t in cred["sources"]))

    def test_exchange_and_cdr_rules_carry_221_tags(self):
        from evplatform.roaming import exchange, reconcile
        ep = [dict(e, url=e["url"].replace("2.3.0", "2.2.1")) for e in EP]
        url = TOKEN_URL.replace("2.3.0", "2.2.1")
        partial = dict(TOKEN)
        del partial["issuer"]
        r = exchange.audit_exchange([{"method": "DELETE", "url": url, "status": 200, "response": OK},
                                     {"method": "PUT", "url": url, "request": partial, "status": 200, "response": OK}],
                                    ep, version="2.2.1")
        self.assertEqual(sorted((f["rule"], f["source"]) for f in r["findings"]),
                         [("ocpi_method", "[OCPI221 §12.2.1]"), ("ocpi_required", "[OCPI221 §12.2.1.2]")])
        self.assertEqual(r["protocol"], "ocpi-2.2.1")
        cdr_ep = [dict(e, url=e["url"].replace("2.3.0", "2.2.1")) for e in CDR_EP]
        rec = [dict(cdr(id="X" * 37)[0], url=cdr_ep[0]["url"])]
        found = reconcile.reconcile(rec, cdr_ep, version="2.2.1")["findings"]
        self.assertEqual([(f["rule"], f["source"]) for f in found], [("cdr_id_length", "[OCPI221 §10.3.1]")])
        self.assertIn("error", exchange.audit_exchange([], version="2.1.1"))


@unittest.skipUnless((ROOT / ".cache/ev-kb/OCPI230.txt").exists() and (ROOT / ".cache/ev-kb/OCPI221.txt").exists(),
                     "no local copy of the OCPI texts")
class Sources(unittest.TestCase):
    def test_every_tag_resolves_to_its_heading(self):
        import ev_kb
        tags = set()
        for f in ("ocpi.py", "exchange.py", "reconcile.py"):
            tags |= set(re.findall(r"\[OCPI2[23][01] §[0-9.]+\]", (ROOT / "evplatform/roaming" / f).read_text()))
        from evplatform.roaming import exchange
        for doc in exchange.VERSIONS.values():
            tags |= {f"[{doc} §{sec}]" for sec, _ in exchange.NA.values()}
            tags |= {f"[{doc} §{sec}]" for sec in exchange.PATCH_SECTIONS.values()}
            tags |= {f"[{doc} §{sec}]" for sec in ("4.1.4", "4.1.7", "5", "10.3.1", "10.4.3")}
        for f in (ROOT / "knowledge/messages/ocpi-2.2.1").glob("*.yaml"):
            tags |= set(re.findall(r"\[OCPI2[23][01] §[0-9.]+\]", f.read_text()))
        for v in ocpi.VERSIONS:
            for row in ocpi.matrix(v)["modules"]:
                tags.add(row["source"])
                tags.update(i["source"] for i in row["interfaces"])
        for tag in sorted(tags):
            doc, sec = tag.strip("[]").split(" ", 1)
            text = (ROOT / f".cache/ev-kb/{doc}.txt").read_text()
            part = ev_kb.locate(sec, text)[0]
            self.assertEqual(part.status, "OK", tag)
            self.assertTrue(text.splitlines()[part.line - 1].strip().startswith(sec[1:] + "."), tag)

    def test_session_only_values_match_the_text(self):
        from evplatform.roaming import reconcile
        lines = (ROOT / ".cache/ev-kb/OCPI230.txt").read_text().splitlines()
        a = next(i for i, ln in enumerate(lines) if ln.startswith("10.4.3. CdrDimensionType"))
        b = next(i for i, ln in enumerate(lines) if ln.startswith("10.4.4."))
        marked = {m.group(1) for ln in lines[a:b] if (m := re.match(r"^([A-Z_]+)\s+Y\s", ln))}
        self.assertEqual(marked, set(reconcile.SESSION_ONLY))


if __name__ == "__main__":
    unittest.main()
