"""Sign-in, roles, limits and what visitors may do."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import auth, gemini_client, store, usage
from app.config import settings
from app.main import app

client = TestClient(app)
PASSWORD = "correct horse battery"
TXT = {"file": ("note.txt", b"Offence under Section 420 of the Indian Penal Code, 1860.")}


@pytest.fixture
def user():
    auth.set_account("asha", PASSWORD, auth.USER, "Asha Rao")
    return bearer("asha")


def bearer(username: str, password: str = PASSWORD) -> dict:
    r = client.post("/api/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_passwords_are_stored_only_as_salted_hashes():
    auth.set_account("asha", PASSWORD, auth.USER, "Asha Rao")
    auth.set_account("ravi", PASSWORD, auth.USER, "Ravi")
    text = store.path_of(auth.ACCOUNTS).read_text()
    saved = store.read(auth.ACCOUNTS)
    assert PASSWORD not in text and saved["asha"]["password"] != saved["ravi"]["password"]


@pytest.mark.parametrize("username, password, role, name", [
    ("a", PASSWORD, "user", "A"), ("Bad Name", PASSWORD, "user", "A"), ("asha", "short", "user", "A"),
    ("asha", PASSWORD, "owner", "A"), ("asha", PASSWORD, "lawyer", "  ")])
def test_bad_accounts_are_refused(username, password, role, name):
    with pytest.raises(ValueError):
        auth.set_account(username, password, role, name)


def test_wrong_name_and_wrong_password_look_the_same(user):
    a = client.post("/api/login", json={"username": "asha", "password": "wrong password"})
    b = client.post("/api/login", json={"username": "nobody", "password": "wrong password"})
    assert (a.status_code, a.json()) == (b.status_code, b.json()) == (401, {"detail": auth.WRONG})


def test_three_wrong_passwords_lock_the_account_for_a_while(user):
    now = time.time()
    for expected in (auth.WRONG, auth.WRONG, auth.LOCKED):
        with pytest.raises(auth.SignInRefused, match=expected.split(".")[0]):
            auth.sign_in("asha", "wrong password", now)
    with pytest.raises(auth.SignInRefused, match="Too many"):
        auth.sign_in("asha", PASSWORD, now + 60)  # even the right password
    assert auth.sign_in("asha", PASSWORD, now + auth.LOCK_SECONDS + 1)[1].name == "Asha Rao"


def test_a_right_password_clears_earlier_mistakes(user):
    for _ in range(3):
        for _ in range(auth.MAX_WRONG - 1):
            with pytest.raises(auth.SignInRefused):
                auth.sign_in("asha", "wrong password")
        auth.sign_in("asha", PASSWORD)


def test_forged_expired_and_damaged_tokens_are_refused(user):
    token = user["Authorization"].split()[1]
    body, signature = token.split(".")
    claims = json.loads(auth._unb64(body))
    forged = auth._b64(json.dumps(claims | {"u": "admin"}).encode())
    assert auth.user_from_token(token).username == "asha"
    assert auth.user_from_token(token, time.time() + auth.TOKEN_SECONDS + 1) is None
    for bad in (f"{forged}.{signature}", f"{body}.{signature[:-2]}xx", body, "", "a.b.c", "é.é", f".{signature}"):
        assert auth.user_from_token(bad) is None, bad


def test_a_session_ends_when_the_password_changes_or_the_account_goes(user):
    assert client.get("/api/me", headers=user).status_code == 200
    auth.set_account("asha", "another password", auth.USER, "Asha Rao")
    assert client.get("/api/me", headers=user).status_code == 401
    fresh = bearer("asha", "another password")
    auth.remove_account("asha")
    assert client.get("/api/me", headers=fresh).status_code == 401


def test_sign_in_attempts_are_limited_per_address(user):
    def attempt(address):
        return client.post("/api/login", json={"username": "x", "password": "y"}, headers={"X-Forwarded-For": address}).status_code

    codes = [attempt(f"9.9.9.{i}, 1.2.3.4")
             for i in range(auth.ATTEMPTS_PER_MINUTE + 1)]  # the first address is typed by the caller and must not matter
    assert codes[-2:] == [401, 429]
    assert attempt("5.6.7.8") == 401
    through_hosting = [attempt(f"7.7.7.7, 8.8.8.{i}") for i in range(auth.ATTEMPTS_PER_MINUTE + 1)]  # the relay changes, not the visitor
    assert through_hosting[-2:] == [401, 429]


def test_what_visitors_can_and_cannot_do():
    assert client.post("/api/analyze", files=TXT).status_code == 401
    assert client.post("/api/precedents/impact", json={"case": {"citations": []}}).status_code == 401
    assert client.post("/api/export/tracked", data={"accepted": '[{"act":"IPC","section":"1","original_text":"a","suggested_text":"b",'
                       '"explanation":""}]'}, files={"file": ("a.docx", b"x")}).status_code == 401
    for path in ("/api/me", "/api/review", "/api/watches"):
        assert client.get(path).status_code == 401, path
    assert client.post("/api/analyze/sample/case1").status_code == 200
    assert client.get("/api/law/IPC/420").status_code == 200


def test_a_visitor_never_triggers_a_paid_explanation(monkeypatch, user):
    calls = []
    monkeypatch.setattr(gemini_client, "generate", lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(RuntimeError("stub")))
    assert client.get("/api/law/IPC/420/explain").json()["sign_in_for_ai"] is True and calls == []
    client.get("/api/law/IPC/420/explain", headers=user)
    assert calls == [1]


def test_daily_document_limit_is_per_account(monkeypatch, user):
    monkeypatch.setattr(usage, "settings", type(settings)(daily_scans_per_user=2, daily_ai_calls=0))
    auth.set_account("ravi", PASSWORD, auth.USER, "Ravi")
    codes = [client.post("/api/analyze", files=TXT, headers=user).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert client.post("/api/analyze", files=TXT, headers=bearer("ravi")).status_code == 200
    assert client.get("/api/me", headers=user).json()["usage"] == {"documents_today": 2, "documents_limit": 2}


def test_a_rejected_file_does_not_use_up_the_limit(user):
    client.post("/api/analyze", files={"file": ("x.exe", b"x")}, headers=user)
    client.post("/api/analyze", files={"file": ("x.txt", b"")}, headers=user)
    assert client.get("/api/me", headers=user).json()["usage"]["documents_today"] == 0


def test_the_site_limit_stops_gemini_but_not_the_rules(monkeypatch):
    class Models:
        calls = 0

        def generate_content(self, **_):
            Models.calls += 1
            raise RuntimeError("stub")

    monkeypatch.setattr(gemini_client, "get_client", lambda: type("C", (), {"models": Models()}))
    monkeypatch.setattr(usage, "settings", type(settings)(daily_ai_calls=2, daily_scans_per_user=0))
    with TestClient(app) as live:  # start-up installs the guard
        body = live.post("/api/analyze/sample/case2").json()
    assert Models.calls == 2 and body["assessments"]
    assert gemini_client._guard is None


def test_usage_that_cannot_be_read_stops_spending(monkeypatch):
    store.path_of(usage.USAGE).parent.mkdir(parents=True, exist_ok=True)
    store.path_of(usage.USAGE).write_text("{broken")
    monkeypatch.setattr(gemini_client, "get_client", lambda: object())
    monkeypatch.setattr(gemini_client, "_guard", usage.claim_ai_call)
    with pytest.raises(gemini_client.DailyLimit):
        gemini_client.generate("m", "x", None)


def test_a_damaged_file_is_never_overwritten(user):
    path = store.path_of(auth.ACCOUNTS)
    path.write_text("{broken")
    assert client.post("/api/login", json={"username": "asha", "password": PASSWORD}).status_code == 503
    with pytest.raises(store.StoreError):
        auth.set_account("ravi", PASSWORD, auth.USER, "Ravi")
    assert path.read_text() == "{broken"


def test_only_admins_see_site_usage(user):
    auth.set_account("boss", PASSWORD, auth.ADMIN, "Admin")
    assert "ai_calls_today" not in client.get("/api/me", headers=user).json()["usage"]
    r = client.get("/api/me", headers=bearer("boss"))
    assert "ai_calls_today" in r.json()["usage"] and r.headers["cache-control"] == "private, no-store"
