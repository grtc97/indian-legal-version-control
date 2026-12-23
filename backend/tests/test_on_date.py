"""Ask by date: the text in force on a given day."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.on_date import answer

client = TestClient(app)
BEFORE, FIRST = date(2024, 6, 30), date(2024, 7, 1)


@pytest.mark.parametrize("act, section, day, status, instead", [
    ("IPC", "420", BEFORE, "In force", None), ("IPC", "420", FIRST, "No longer in force", "BNS"),
    ("BNS", "318(4)", BEFORE, "Not yet in force", "IPC"), ("BNS", "318(4)", FIRST, "In force", None),
    ("IPC", "377", BEFORE, "In force", None), ("IPC", "377", FIRST, "No longer in force", None),
    ("IT Act", "66A", date(2009, 10, 26), "Not yet in force", None), ("IT Act", "66A", date(2012, 1, 1), "In force", None),
    ("IT Act", "66A", date(2015, 3, 24), "Struck down", None), ("BNS", "106(2)", date(2025, 1, 1), "Not brought into force", None),
    ("Constitution", "Article 14", date(2000, 1, 1), "In force", None)])
def test_status_changes_on_the_right_day(act, section, day, status, instead):
    a = answer(act, section, day)
    assert a["found"] and a["status"] == status, a["headline"]
    assert (a["instead"] or {}).get("act") == instead
    assert a["text"] or a["instead"] or status == "Not yet in force"


def test_later_rulings_are_mentioned():
    notes = " ".join(answer("IT Act", "66A", date(2012, 1, 1))["notes"])
    assert "After this date: struck down on 24 March 2015" in notes and "reaches back" in notes
    assert "Read down on 6 September 2018" in " ".join(answer("IPC", "377", date(2020, 1, 1))["notes"])


def test_the_limits_of_the_records_are_stated():
    notes = " ".join(answer("IPC", "420", date(1990, 1, 1))["notes"])
    assert "just before 1 July 2024" in notes and "earlier amendments" in notes and "not signed off" in notes and "FIR" in notes
    assert "earlier amendments" not in " ".join(answer("BNS", "318(4)", date(2025, 1, 1))["notes"])


def test_state_changes_appear_only_for_that_state():
    up, mh, none = (" ".join(answer("CrPC", "438", date(2020, 1, 1), s)["notes"]) for s in ("Uttar Pradesh", "Maharashtra", None))
    assert "Uttar Pradesh: from 6 June 2019" in up and "separate records for Uttar Pradesh" in mh and "Choose the state" in none


def test_unknown_sections_are_not_guessed():
    unknown = answer("IPC", "999", FIRST)
    assert unknown["found"] is False and unknown["suggestions"] == [] and "text" not in unknown
    assert "318(4)" in answer("BNS", "318", FIRST)["suggestions"]


def test_api():
    r = client.get("/api/on-date", params={"act": "Indian Penal Code", "section": "Section 420", "day": "2023-10-10"}).json()
    assert r["asked"]["act"] == "IPC" and r["status"] == "In force" and any(h["after_date"] for h in r["timeline"])
    assert client.get("/api/on-date", params={"act": "IPC", "section": "420", "day": "yesterday"}).status_code == 422


def test_a_reversed_ruling_is_not_reported_as_the_last_word():
    during = answer("IPC", "309", date(1995, 1, 1))
    assert during["status"] == "Struck down" and "reversed that on 21 March 1996" in during["headline"]
    after = answer("IPC", "309", date(2000, 1, 1))
    assert after["status"] == "In force" and "that ended on 21 March 1996" in " ".join(after["notes"])
