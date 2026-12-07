"""Monthly freshness review (plan F9-04)."""
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import ev_kb  # noqa: E402
import freshness_review as fr  # noqa: E402


def test_months_before_clamps_the_day():
    assert fr.months_before(dt.date(2026, 12, 7), 12) == dt.date(2025, 12, 7)
    assert fr.months_before(dt.date(2027, 3, 31), 1) == dt.date(2027, 2, 28)
    assert fr.months_before(dt.date(2026, 1, 15), 1) == dt.date(2025, 12, 15)


def test_every_registered_source_is_reviewed():
    assert {e["id"] for e in fr.source_entries(ROOT)} == set(ev_kb.load_sources(ROOT))


def test_repository_has_dates_everywhere():
    r = fr.review(ROOT, dt.date(2026, 12, 7))
    assert r["knowledge"]["checked"] > 100
    assert r["knowledge"]["missing_or_invalid"] == [] and r["sources"]["missing_or_invalid"] == []


def test_everything_is_due_a_year_after_the_newest_date():
    r = fr.review(ROOT, dt.date(2030, 1, 1))
    assert len(r["knowledge"]["stale"]) == r["knowledge"]["checked"]
    assert len(r["sources"]["stale"]) == r["sources"]["checked"]
    assert r["due"] == r["knowledge"]["checked"] + r["sources"]["checked"]


def _tree(tmp: Path) -> Path:
    (tmp / "knowledge" / "a").mkdir(parents=True)
    (tmp / "sources").mkdir()
    (tmp / "knowledge" / "a" / "old.yaml").write_text("last_verified: 2024-05-01\n")
    (tmp / "knowledge" / "a" / "new.yaml").write_text("last_verified: '2026-11-30'\n")
    (tmp / "knowledge" / "a" / "none.yaml").write_text("title: x\n")
    (tmp / "knowledge" / "a" / "bad.yaml").write_text("last_verified: soon\n")
    (tmp / "knowledge" / "a" / "_template.yaml").write_text("last_verified: ''\n")
    (tmp / "sources" / "reg.yaml").write_text(
        "retrieved: 2024-01-01\n"
        "packages:\n"
        "  - id: pkg\n    url: https://example.invalid/p\n    retrieved: 2026-12-01\n"
        "    documents:\n      - {id: D1, title: doc in fresh package}\n"
        "  - id: D2\n    title: old document\n")
    (tmp / "sources" / "niedostepne.yaml").write_text("- {co: norm, dlaczego: paid}\n")
    return tmp


def test_classifies_stale_missing_and_inherits_retrieved(tmp_path):
    r = fr.review(_tree(tmp_path), dt.date(2026, 12, 7))
    assert [e["path"] for e in r["knowledge"]["stale"]] == ["knowledge/a/old.yaml"]
    assert {e["path"]: e["problem"] for e in r["knowledge"]["missing_or_invalid"]} == {
        "knowledge/a/bad.yaml": "last_verified is not a date", "knowledge/a/none.yaml": "no last_verified"}
    assert r["knowledge"]["checked"] == 4
    assert [(e["id"], e["retrieved"]) for e in r["sources"]["stale"]] == [("D2", "2024-01-01")]
    assert r["sources"]["checked"] == 2 and r["due"] == 4


def test_cli(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(fr, "ROOT", _tree(tmp_path))
    assert fr.main(["--today", "2026-12-07"]) == 0
    out = capsys.readouterr().out
    assert "`knowledge/a/old.yaml`: last_verified 2024-05-01" in out and "`D2` (reg.yaml)" in out
    assert fr.main(["--today", "2026-12-07", "--fail-on-stale", "--json"]) == 1
