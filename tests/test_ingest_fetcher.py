"""Tests of the fetcher (evplatform/ingest/fetcher.py). No network: the transport is injected."""
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evplatform.ingest import fetcher as f  # noqa: E402

URL = "https://docs.example.org/spec.html"
POLICY = f.Policy({"docs.example.org"}, {"www.iea.org": "none"}, {"https://docs.example.org/manual.pdf"})


def page(body: str, status=200, headers=None, final=URL):
    h = {"Content-Type": "text/html"} | (headers or {})
    return lambda url, hdrs: f.Response(status, h, body.encode(), final)


class TestPolicy(unittest.TestCase):
    def test_unregistered_host_is_denied(self):
        self.assertEqual(f.fetch("https://evil.example/x", POLICY, page("x")).status, f.DENIED)

    def test_blocked_host_needs_a_human(self):
        p = f.Policy({"www.iea.org"}, {"www.iea.org": "none"}, set())
        self.assertEqual(f.fetch("https://www.iea.org/r", p, page("x")).status, f.NEEDS_HUMAN)

    def test_manual_document_is_never_fetched(self):
        called = []
        r = f.fetch("https://docs.example.org/manual.pdf", POLICY, lambda u, h: called.append(1))
        self.assertEqual(r.status, f.NEEDS_HUMAN)
        self.assertFalse(called)

    def test_real_registry_loads(self):
        p = f.Policy.from_registry(ROOT)
        self.assertIn("www.iea.org", p.blocked_hosts)
        self.assertTrue(p.allowed_hosts)


class TestFetch(unittest.TestCase):
    def test_new_then_unchanged_then_changed(self):
        r1 = f.fetch(URL, POLICY, page("<p>one</p>"))
        self.assertEqual(r1.status, f.NEW)
        prior = f.Prior(r1.sha256, r1.content_hash)
        self.assertEqual(f.fetch(URL, POLICY, page("<p>one</p>"), prior).status, f.UNCHANGED)
        self.assertEqual(f.fetch(URL, POLICY, page("<p>two</p>"), prior).status, f.CHANGED)

    def test_dynamic_page_ignores_markup_and_scripts(self):
        a = f.fetch(URL, POLICY, page("<html><script>var t=1</script><p>List  v1</p></html>"))
        b = f.fetch(URL, POLICY, page("<html><script>var t=2</script><div>List v1</div></html>"))
        self.assertNotEqual(a.sha256, b.sha256)
        self.assertEqual(a.content_hash, b.content_hash)

    def test_not_modified_keeps_the_prior_hashes(self):
        prior = f.Prior("a" * 64, "b" * 64, etag='"x"')
        seen = {}
        def tr(url, hdrs):
            seen.update(hdrs)
            return f.Response(304, {}, b"", URL)
        r = f.fetch(URL, POLICY, tr, prior)
        self.assertEqual((r.status, r.sha256), (f.UNCHANGED, "a" * 64))
        self.assertEqual(seen["If-None-Match"], '"x"')
        self.assertNotIn("@", seen["User-Agent"])

    def test_challenge_is_not_retried(self):
        self.assertEqual(f.fetch(URL, POLICY, page("", status=202)).status, f.NEEDS_HUMAN)
        self.assertEqual(f.fetch(URL, POLICY, page("", status=403)).status, f.NEEDS_HUMAN)

    def test_redirect_to_another_host_is_refused(self):
        self.assertEqual(f.fetch(URL, POLICY, page("x", final="https://other.example/x")).status, f.DENIED)

    def test_network_error_is_a_result(self):
        def boom(u, h):
            raise OSError("down")
        self.assertEqual(f.fetch(URL, POLICY, boom).status, f.ERROR)

    def test_keep_gets_the_bytes_only_for_new_content(self):
        kept = []
        r = f.fetch(URL, POLICY, page("<p>a</p>"), keep=lambda h, b: kept.append(h))
        self.assertEqual(kept, [r.sha256])
        kept.clear()
        f.fetch(URL, POLICY, page("<p>a</p>"), f.Prior(r.sha256, r.content_hash), keep=lambda h, b: kept.append(h))
        self.assertEqual(kept, [])

    def test_result_has_no_body(self):
        self.assertNotIn("body", f.fetch(URL, POLICY, page("secret text")).as_dict())


if __name__ == "__main__":
    unittest.main()
