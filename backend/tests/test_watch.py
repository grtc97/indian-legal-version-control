"""Case watch: alerts when the law behind a saved case changes, and nothing else is kept."""
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import auth, data_store, store, watch
from app.data_store import LawIndex
from app.main import app

client = TestClient(app)
PASSWORD = "correct horse battery"
CASE = {"label": "Sessions matter 12", "state": "Maharashtra",
        "offence_date": "2023-10-10", "fir_date": "2024-08-20", "filing_date": "2024-09-05",
        "sections": [{"act": "IPC", "section": "420"}, {"act": "Indian Penal Code", "section": "Section 420"},
                     {"act": "CrPC", "section": "438"}]}


def headers(name: str) -> dict:
    auth.set_account(name, PASSWORD, auth.USER, name)
    return {"Authorization": f"Bearer {auth.sign_in(name, PASSWORD)[0]}"}


def save(h: dict, **extra) -> dict:
    r = client.post("/api/watches", json=CASE | extra, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def alerts(h: dict) -> list[dict]:
    return client.get("/api/watches", headers=h).json()["watches"][0]["alerts"]


def with_event(monkeypatch, **changes) -> None:
    index = data_store.get_index()
    event = replace(index.events_for("IPC", "420")[0], **changes)
    kept = [e for e in index.events if e.event_id != event.event_id]
    monkeypatch.setattr(watch, "get_index", lambda: LawIndex([*kept, event], index.source))


def test_a_new_watch_has_no_alerts_and_no_duplicate_sections():
    h = headers("asha")
    w = save(h)
    assert w["sections"] == [{"act": "IPC", "section": "420"}, {"act": "CrPC", "section": "438"}] and alerts(h) == []


def test_only_citations_dates_and_the_label_are_stored():
    save(headers("asha"), document_text="SECRET", filename="SECRET.docx", court="SECRET",
         sections=[{"act": "IPC", "section": "420", "context": "SECRET sentence"}])
    assert "SECRET" not in store.path_of(watch.WATCHES).read_text()


def test_a_new_event_raises_an_alert_until_it_is_read(monkeypatch):
    h = headers("asha")
    w = save(h)
    with_event(monkeypatch, event_id="ipc-420-amended", event_type="Amended", event_date=date(2024, 1, 1), key_delta="New penalty")
    found = alerts(h)
    assert any(a["kind"] == "New change to a section" and a["detail"] == "New penalty" for a in found)
    assert client.post(f"/api/watches/{w['id']}/read", headers=h).json()["alerts"] == [] and alerts(h) == []


def test_a_corrected_record_raises_an_alert_but_a_sign_off_does_not(monkeypatch):
    h = headers("asha")
    save(h)
    original = data_store.get_index().events_for("IPC", "420")[0]
    with_event(monkeypatch, event_id=original.event_id, verified=True, verified_by="A lawyer")
    assert alerts(h) == []
    with_event(monkeypatch, event_id=original.event_id, text_after="Corrected text")
    assert [a["kind"] for a in alerts(h)] == ["Record corrected"]


def test_a_changed_answer_shows_the_old_one(monkeypatch):
    h = headers("asha")
    save(h)
    original = data_store.get_index().events_for("IPC", "420")[0]
    with_event(monkeypatch, event_id=original.event_id, event_date=date(2023, 1, 1))
    changed = next(a for a in alerts(h) if a["kind"] == "Answer changed")
    assert changed["before"] == "Old law still applies" and changed["title"].startswith("IPC 420: ")


def test_a_judgment_that_is_overruled_later_raises_an_alert(monkeypatch):
    h = headers("asha")
    known = data_store.get_treatments()
    monkeypatch.setattr(watch.goodlaw, "get_treatments", lambda: [])
    save(h, judgments=["Salauddin Abdulsamad Shaikh v. State of Maharashtra, (1996) 1 SCC 667"])
    monkeypatch.setattr(watch.goodlaw, "get_treatments", lambda: known)
    assert [a["kind"] for a in alerts(h)] == ["Judgment no longer safe to cite"]


def test_a_new_binding_judgment_on_the_topic_raises_an_alert(monkeypatch):
    h = headers("asha")
    real = watch.match_precedents
    monkeypatch.setattr(watch, "match_precedents", lambda *a: [])
    save(h, filing_date="2026-06-12", topics="LL.B. attendance shortage, Bar Council of India, Rule 12, detention")
    monkeypatch.setattr(watch, "match_precedents", real)
    assert "New binding judgment" in [a["kind"] for a in alerts(h)]


def test_users_cannot_touch_each_others_cases():
    a, b = headers("asha"), headers("ravi")
    w = save(a)
    assert client.get("/api/watches", headers=b).json()["watches"] == []
    assert client.post(f"/api/watches/{w['id']}/read", headers=b).status_code == 404
    assert client.delete(f"/api/watches/{w['id']}", headers=b).status_code == 404
    assert client.delete(f"/api/watches/{w['id']}", headers=a).status_code == 204
    assert client.get("/api/watches", headers=a).json()["watches"] == []


@pytest.mark.parametrize("extra", [{"label": "  "}, {"label": "x" * 81}, {"sections": []}, {"offence_date": "soon"}])
def test_bad_input_is_refused(extra):
    assert client.post("/api/watches", json=CASE | extra, headers=headers("asha")).status_code == 422
