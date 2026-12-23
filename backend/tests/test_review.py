"""Lawyer sign-off: who may sign, what it changes, and when it lapses."""
import copy
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import auth, data_store, signoffs, store
from app.applicability import assess_citation
from app.main import app
from app.models import ExtractedCase

client = TestClient(app)
PASSWORD = "correct horse battery"


def headers(role: str) -> dict:
    auth.set_account(role, PASSWORD, role, f"The {role}")
    return {"Authorization": f"Bearer {auth.sign_in(role, PASSWORD)[0]}"}


def record(record_id: str) -> dict:
    return next(r for r in signoffs.review_list() if r["id"] == record_id)


def decide(record_id: str, h: dict, decision="approved", note="", fingerprint=None):
    body = {"decision": decision, "fingerprint": fingerprint or record(record_id)["fingerprint"], "note": note}
    return client.post(f"/api/review/{record_id}", json=body, headers=h)


def test_every_record_is_listed_with_the_riskiest_first():
    items = signoffs.review_list()
    assert len(items) == len(data_store.base_index().events) + len(data_store.base_treatments())
    assert len({i["id"] for i in items}) == len(items)
    assert [i["priority"] for i in items] == sorted(i["priority"] for i in items)
    assert sum(i["state"] == "signed" for i in items) == 2  # the two Constitution rows


@pytest.mark.parametrize("role, reads, signs", [("user", 403, 403), ("admin", 200, 403), ("lawyer", 200, 200)])
def test_only_a_lawyer_can_sign_off(role, reads, signs):
    h = headers(role)
    assert client.get("/api/review", headers=h).status_code == reads
    assert decide("it-act-66a-enacted", h).status_code == signs


def test_sign_off_records_who_and_when_and_reaches_the_law_data():
    assert not data_store.get_index().find("IT Act", "66A").verified
    body = decide("it-act-66a-enacted", headers("lawyer")).json()
    assert (body["state"], body["by"]) == ("signed", "The lawyer") and body["on"]
    e = next(e for e in data_store.get_index().events if e.event_id == "it-act-66a-enacted")
    assert e.verified and e.verified_by == "The lawyer" and e.verified_on == body["on"]
    assert not next(e for e in data_store.base_index().events if e.event_id == "it-act-66a-enacted").verified


def test_signing_a_court_ruling_changes_the_answer_and_covers_its_judgment():
    case = ExtractedCase(offence_date=date(2020, 1, 1))
    assert assess_citation("IT Act", "66A", case, data_store.get_index()).status.value == "Needs review"
    decide("it-act-66a-struck-down", headers("lawyer"))
    assert data_store.find_judgment("sc_shreya_singhal_2015")["verified"] is True
    assert data_store.base_judgment("sc_shreya_singhal_2015")["verified"] is False
    assert assess_citation("IT Act", "66A", case, data_store.get_index()).status.value == "Struck down"


def test_asking_for_a_change_needs_a_note_and_does_not_verify():
    h = headers("lawyer")
    assert decide("ipc-377-repealed", h, "changes").status_code == 422
    assert decide("ipc-377-repealed", h, "changes", "Wrong date").json()["note"] == "Wrong date"
    assert not next(e for e in data_store.get_index().events if e.event_id == "ipc-377-repealed").verified


def test_withdrawing_keeps_the_trace():
    h = headers("lawyer")
    decide("ipc-377-repealed", h)
    assert decide("ipc-377-repealed", h, "withdrawn").json()["state"] == "waiting"
    assert [x["decision"] for x in store.read(signoffs.LOG)["ipc-377-repealed"]] == ["approved", "withdrawn"]


def test_sign_off_lapses_when_the_judgment_behind_it_changes(monkeypatch):
    decide("ipc-377-read-down", headers("lawyer"))
    edited = copy.deepcopy(data_store.load_judgments())
    next(j for j in edited["judgments"] if j["id"] == "sc_navtej_johar_2018")["holding_summary"] = "Something else"
    monkeypatch.setattr(data_store, "load_judgments", lambda: edited)
    data_store.refresh_signoffs()
    assert record("ipc-377-read-down")["state"] == "lapsed"
    assert not next(e for e in data_store.get_index().events if e.event_id == "ipc-377-read-down").verified


def test_a_record_that_changed_since_it_was_opened_cannot_be_signed():
    h = headers("lawyer")
    assert decide("ipc-377-repealed", h, fingerprint="old").status_code == 409
    assert client.post("/api/review/nope", json={"decision": "approved", "fingerprint": "x"}, headers=h).status_code == 404


def test_overruled_judgment_records_can_be_signed_too():
    assert decide("koushal-overruled", headers("lawyer")).json()["state"] == "signed"
    assert next(t for t in data_store.get_treatments() if t["id"] == "koushal-overruled")["verified"] is True


def test_unreadable_sign_offs_count_as_unverified():
    decide("ipc-377-repealed", headers("lawyer"))
    store.path_of(signoffs.SIGNOFFS).write_text("{broken")
    data_store.refresh_signoffs()
    assert not data_store.get_index().find("IPC", "377").verified
