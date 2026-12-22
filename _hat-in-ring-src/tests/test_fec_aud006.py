"""FEC matching by candidate ID only, plus FEC client coverage (AUD-006, queue Q-006).

Offline: the HTTP session is mocked, no network.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from hatring import fec as fecmod
from hatring.fec import FecClient, FecSignal
from hatring.merge import Dataset
from hatring.scoring import derive_status

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 22)


def _sig(**over):
    base = dict(fec_id="P99999999", name="KELLY, MARK", party="Independent",
                key="declared", confidence="Very high",
                headline="Filed FEC Statement of Candidacy (Form 2)",
                filing_date="2026-12-12", committee_id=None)
    base.update(over)
    return FecSignal(**base)


def _board():
    return json.loads((ROOT / "data" / "candidates.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- namesake
def test_namesake_filer_does_not_flip_record_and_goes_to_review(tmp_path):
    recs = _board()
    kelly = next(r for r in recs if r["id"] == "kelly")
    before = derive_status(kelly["keys"])
    ds = Dataset(recs, today=TODAY)
    ds.update([], [_sig()], tmp_path / "signals.jsonl")
    kelly = ds.by_id["kelly"]
    assert derive_status(kelly["keys"]) == before
    assert "declared" not in kelly["keys"]
    assert "P99999999" not in (kelly.get("fec_ids") or [])
    held = [r for r in ds.review if r.get("fec_id") == "P99999999"]
    assert held and held[0]["kind"] == "fec-unmatched"


def test_known_candidate_id_still_binds(tmp_path):
    recs = _board()
    ds = Dataset(recs, today=TODAY)
    g = ds.by_id["greaney"]
    assert "P80009384" in g["fec_ids"]
    ds.apply_fec(_sig(fec_id="P80009384", name="GREANEY, DAN", committee_id="C1"))
    assert "declared" in ds.by_id["greaney"]["keys"]


def test_same_name_with_known_id_binds_by_id_only(tmp_path):
    rec = {"id": "jane", "name": "Jane Roe", "party": "Democrat", "role": "x",
           "bucket": "considering", "keys": ["softConsidering"], "conf": "Low",
           "delta": 0, "lastSignal": "2026-05-01", "headline": "h", "why": "w",
           "quote": "", "tags": [], "fec_ids": ["P80000002"]}
    ds = Dataset([rec], today=TODAY)
    assert ds.apply_fec(_sig(fec_id="P80000002", name="ROE, JANE", key="exploratory")) is True
    assert "exploratory" in rec["keys"]
    # a different ID with the same name does not bind
    ds2 = Dataset([dict(rec, keys=["softConsidering"])], today=TODAY)
    assert ds2.apply_fec(_sig(fec_id="P80007777", name="ROE, JANE")) is False
    assert "declared" not in ds2.by_id["jane"]["keys"]


# ---------------------------------------------------------------- client mocks
class _Resp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.headers = {}

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(fecmod.time, "sleep", lambda *_: None)


def test_get_retries_after_429_then_succeeds():
    s = _Session([_Resp(429), _Resp(429), _Resp(200, {"results": [1]})])
    c = FecClient(api_key="k", session=s)
    assert c._get("/x/") == {"results": [1]}
    assert len(s.calls) == 3


def test_get_exhausted_retries_raises():
    s = _Session([_Resp(429)] * 4)
    c = FecClient(api_key="k", session=s)
    with pytest.raises(RuntimeError):
        c._get("/x/")
    assert len(s.calls) == 4


def test_get_http_error_raises():
    c = FecClient(api_key="k", session=_Session([_Resp(500)]))
    with pytest.raises(RuntimeError):
        c._get("/x/")


def test_demo_key_fallback(monkeypatch):
    monkeypatch.delenv("FEC_API_KEY", raising=False)
    assert FecClient(api_key="", session=_Session([])).using_demo_key


def _cand(cid, name, status="C", committees=None, years=(2028,), **extra):
    row = {"candidate_id": cid, "name": name, "party": "DEM",
           "candidate_status": status, "election_years": list(years),
           "first_file_date": "2026-05-01"}
    if committees is not None:
        row["principal_committees"] = committees
    row.update(extra)
    return row


def test_pagination_across_three_pages_and_year_filter():
    pages = [
        _Resp(200, {"results": [_cand("P1", "A, A"), _cand("P2", "B, B", years=(2024,))],
                    "pagination": {"pages": 3}}),
        _Resp(200, {"results": [_cand("P3", "C, C", years=(), active_through=2028)],
                    "pagination": {"pages": 3}}),
        _Resp(200, {"results": [_cand("P4", "D, D")], "pagination": {"pages": 3}}),
    ]
    s = _Session(pages)
    ids = [r["candidate_id"] for r in FecClient(api_key="k", session=s).presidential_candidates(2028)]
    assert ids == ["P1", "P3", "P4"]
    assert [c[1]["page"] for c in s.calls] == [1, 2, 3]


def test_signals_declared_exploratory_mapping():
    rows = [
        _cand("P1", "STAT, C", status="C"),
        _cand("P2", "CMTE, D", status="N", committees=[{"committee_id": "C2"}]),
        _cand("P3", "NONE, E", status="N"),
        _cand("P4", "TOPLEVEL, F", status="N", committee_id="C4"),
    ]
    s = _Session([_Resp(200, {"results": rows, "pagination": {"pages": 1}})])
    sigs = {x.fec_id: x for x in FecClient(api_key="k", session=s).signals(2028)}
    assert sigs["P1"].key == "declared" and sigs["P1"].confidence == "Very high"
    assert sigs["P2"].key == "declared" and sigs["P2"].committee_id == "C2"
    assert sigs["P3"].key == "exploratory" and sigs["P3"].confidence == "High"
    assert sigs["P4"].key == "declared" and sigs["P4"].committee_id == "C4"
    assert sigs["P1"].display_name() == "C Stat"


def test_terminated_committee_is_not_declared():
    # Royce White's committee closed Nov 23 with $0: a terminated committee is
    # not evidence of a live candidacy.
    rows = [
        _cand("P5", "WHITE, ROYCE", status="N",
              committees=[{"committee_id": "C5", "committee_status": "terminated"}]),
        _cand("P6", "OTHER, G", status="N",
              committees=[{"committee_id": "C6", "committee_status": "T"}]),
        _cand("P7", "LIVE, H", status="N",
              committees=[{"committee_id": "C7", "committee_status": "active"},
                          {"committee_id": "C8", "committee_status": "terminated"}]),
    ]
    s = _Session([_Resp(200, {"results": rows, "pagination": {"pages": 1}})])
    sigs = {x.fec_id: x for x in FecClient(api_key="k", session=s).signals(2028)}
    assert sigs["P5"].key == "exploratory"
    assert sigs["P6"].key == "exploratory"
    assert sigs["P7"].key == "declared"


def test_candidate_totals_falls_through_cycles_and_handles_errors():
    s = _Session([_Resp(200, {"results": []}),
                  _Resp(200, {"results": [{"receipts": 10.0, "disbursements": 4.0,
                                           "last_cash_on_hand_end_period": 6.0,
                                           "last_debts_owed_by_committee": 0,
                                           "committee_name": "X", "coverage_end_date": "2026-09-30",
                                           "cycle": 2026}]})])
    t = FecClient(api_key="k", session=s).candidate_totals("P80009384", 2028, today=date(2027, 3, 1))
    assert t["receipts"] == 10.0 and t["cycle"] == 2026
    assert t["source"].endswith("/P80009384/")
    s = _Session([_Resp(200, {"results": []}), _Resp(200, {"results": []})])
    assert FecClient(api_key="k", session=s).candidate_totals("P0", 2028, today=date(2027, 3, 1)) is None
    s = _Session([_Resp(500)])
    assert FecClient(api_key="k", session=s).candidate_totals("P0", 2028, today=TODAY) is None


def test_reporting_cycles():
    assert fecmod.reporting_cycles(2028, date(2026, 12, 22)) == [2026]
    assert fecmod.reporting_cycles(2028, date(2027, 3, 1)) == [2028, 2026]
