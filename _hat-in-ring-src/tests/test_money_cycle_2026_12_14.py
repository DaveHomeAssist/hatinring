"""FEC reporting-cycle fix (2026-12-14, hatinring audit DATA-005).

OpenFEC files a 2028 presidential campaign's totals under reporting cycle 2026
until 2027 starts; `cycle=2028` returns zero rows. The money panel was empty
for every filer because money.py asked for 2028. Fixture rows are real OpenFEC
/candidate/{id}/totals/?cycle=2026 responses captured 2026-12-14 (DEMO_KEY).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from hatring import money
from hatring.fec import DEMO_KEY, FecClient, reporting_cycles

FIX = json.loads((Path(__file__).parent / "fixtures" / "fec_totals_cycle2026.json")
                 .read_text(encoding="utf-8"))
GREANEY, JORGENSEN = "P80009384", "P00013524"


class _Resp:
    def __init__(self, status, payload):
        self.status_code, self._p = status, payload

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeFec:
    """Behaves like OpenFEC: a row only exists for reporting cycle 2026."""

    def __init__(self, fail_with=None):
        self.headers, self.calls, self.fail_with = {}, [], fail_with

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params)))
        if self.fail_with:
            return _Resp(self.fail_with, {"error": "x"})
        fid = url.split("/candidate/")[1].split("/")[0]
        rows = FIX.get(fid, []) if params.get("cycle") == 2026 else []
        return _Resp(200, {"results": rows[: params.get("per_page", 20)]})


def _client(**kw):
    return FecClient(session=_FakeFec(**kw))


# ---- cycle resolution -------------------------------------------------------

@pytest.mark.parametrize("today,expected", [
    (date(2026, 12, 14), [2026]),          # 2028 cycle has not begun -> 2026 only
    (date(2026, 1, 1), [2026]),
    (date(2027, 1, 1), [2028, 2026]),      # 2028 cycle open, 2026 is the fallback
    (date(2028, 6, 1), [2028, 2026]),
    (date(2030, 1, 1), [2028, 2026]),      # never reaches into a previous campaign
])
def test_reporting_cycles(today, expected):
    assert reporting_cycles(2028, today) == expected


def test_never_asks_for_a_cycle_that_has_not_started():
    assert 2028 not in reporting_cycles(2028, date(2026, 12, 14))


# ---- client -----------------------------------------------------------------

def test_candidate_totals_finds_2026_rows_for_a_2028_campaign():
    c = _client()
    t = c.candidate_totals(GREANEY, cycle=2028, today=date(2026, 12, 14))
    assert t["cycle"] == 2026 and t["receipts"] == pytest.approx(78022.97)
    assert t["disbursements"] == pytest.approx(46542.15)
    assert [p["cycle"] for _, p in c.s.calls] == [2026]      # one call, right cycle


def test_falls_back_to_2026_when_2028_is_empty():
    c = _client()
    t = c.candidate_totals(JORGENSEN, cycle=2028, today=date(2027, 3, 1))
    assert t["cycle"] == 2026
    assert [p["cycle"] for _, p in c.s.calls] == [2028, 2026]


def test_api_error_is_not_treated_as_no_data():
    c = _client(fail_with=500)
    assert c.candidate_totals(GREANEY, today=date(2027, 3, 1)) is None
    assert len(c.s.calls) == 1                                # stopped at the error


def test_unknown_candidate_returns_none():
    assert _client().candidate_totals("P99999999") is None


# ---- DEMO_KEY fallback ------------------------------------------------------

def test_demo_key_when_env_unset(monkeypatch):
    monkeypatch.delenv("FEC_API_KEY", raising=False)
    assert FecClient().api_key == DEMO_KEY


def test_demo_key_when_env_empty(monkeypatch):
    # An unset GitHub secret expands to "" in the workflow env.
    monkeypatch.setenv("FEC_API_KEY", "")
    c = FecClient()
    assert c.api_key == DEMO_KEY and c.using_demo_key


def test_real_key_is_used_when_set(monkeypatch):
    monkeypatch.setenv("FEC_API_KEY", "abc123")
    c = FecClient()
    assert c.api_key == "abc123" and not c.using_demo_key


# ---- end to end (offline, DEMO_KEY) ----------------------------------------

def test_money_refresh_populates_both_filers_with_demo_key(tmp_path, monkeypatch):
    monkeypatch.delenv("FEC_API_KEY", raising=False)
    fake = _FakeFec()
    client = FecClient(session=fake)
    assert client.using_demo_key
    recs = [{"id": "greaney", "fec_ids": [GREANEY]},
            {"id": "jorgensen", "fec_ids": [JORGENSEN]},
            {"id": "newsom"}]
    out = tmp_path / "financials.json"
    fin = money.refresh(recs, out, client=client, today=date(2026, 12, 14))
    assert set(fin) == {"greaney", "jorgensen"}                # non-filer absent
    assert fin["greaney"]["cycle"] == 2026
    assert fin["greaney"]["receipts"] == pytest.approx(78022.97)
    assert fin["jorgensen"]["receipts"] == pytest.approx(11766.14)
    assert all(p["api_key"] == DEMO_KEY for _, p in fake.calls)
    assert all(p["cycle"] != 2028 for _, p in fake.calls)
    assert json.loads(out.read_text(encoding="utf-8")) == fin


def test_refresh_degrades_gracefully_and_keeps_prior(tmp_path, caplog):
    out = tmp_path / "financials.json"
    prior = {"greaney": {"receipts": 1.0, "fetched": "2026-12-01"}}
    out.write_text(json.dumps(prior), encoding="utf-8")
    client = _client(fail_with=500)
    client.api_key = DEMO_KEY
    with caplog.at_level("WARNING"):
        fin = money.refresh([{"id": "greaney", "fec_ids": [GREANEY]}], out,
                            client=client, today=date(2026, 12, 14))
    assert fin == prior                                        # never blanked
    assert "FEC_API_KEY is unset" in caplog.text               # loud, not fatal


def test_refresh_resolves_cycle_from_injected_today_not_wall_clock(tmp_path, monkeypatch):
    """Regression for the 2027-01-01 daily failure: refresh(today=2026-12-14)
    must ask only for reporting cycle 2026 even when the real clock is in 2027."""
    import datetime as _dt

    class _Future(_dt.date):
        @classmethod
        def today(cls):
            return cls(2027, 6, 1)

    from hatring import fec as fecmod
    monkeypatch.setattr(fecmod, "date", _Future)
    monkeypatch.setattr(money, "date", _Future)
    fake = _FakeFec()
    fin = money.refresh([{"id": "greaney", "fec_ids": [GREANEY]},
                         {"id": "jorgensen", "fec_ids": [JORGENSEN]}],
                        tmp_path / "financials.json",
                        client=FecClient(session=fake), today=date(2026, 12, 14))
    assert [p["cycle"] for _, p in fake.calls] == [2026, 2026]
    assert fin["greaney"]["receipts"] == pytest.approx(78022.97)


def test_refresh_in_2027_tries_2028_then_falls_back_to_2026(tmp_path):
    """From 2027 the 2028 reporting cycle is open: query 2028 first, fall back
    to 2026 while 2028 has no rows, so the money panel keeps its figures."""
    fake = _FakeFec()
    fin = money.refresh([{"id": "greaney", "fec_ids": [GREANEY]},
                         {"id": "jorgensen", "fec_ids": [JORGENSEN]}],
                        tmp_path / "financials.json",
                        client=FecClient(session=fake), today=date(2027, 1, 1))
    assert [p["cycle"] for _, p in fake.calls] == [2028, 2026, 2028, 2026]
    assert fin["greaney"]["cycle"] == 2026
    assert fin["greaney"]["receipts"] == pytest.approx(78022.97)
    assert fin["jorgensen"]["receipts"] == pytest.approx(11766.14)
