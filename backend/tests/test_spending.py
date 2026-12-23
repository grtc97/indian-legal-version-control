"""What keeps the Gemini bill and the load down: daily token budget, kill switch and per-visitor limit. No network, no Gemini."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import cache, config, gemini_client, law_diff, precedent_brief, ratelimit, store, usage
from app.gemini_client import AISwitchedOff, DailyBudget, fallback_reason, generate
from app.main import SAMPLES, app
from app.pipeline import analyze

client = TestClient(app)
REAL_GET_CLIENT = gemini_client.get_client.__wrapped__  # conftest replaces it for every test
CALL = usage.SMALLEST_CALL  # what a short call books before its real count is known


def configure(monkeypatch, **changes) -> None:
    new = replace(config.settings, **changes)
    for module in (usage, gemini_client, ratelimit):
        monkeypatch.setattr(module, "settings", new)


class Gemini:
    """A stand-in that reports fixed token counts."""

    def __init__(self, tokens=(1000, 500, 500), error: Exception | None = None):
        self.calls, self.tokens, self.error, self.models = 0, tokens, error, self

    def generate_content(self, **_):
        self.calls += 1
        if self.error:
            raise self.error
        prompt, out, thinking = self.tokens
        meta = SimpleNamespace(prompt_token_count=prompt, candidates_token_count=out, thoughts_token_count=thinking)
        return SimpleNamespace(text="ok", usage_metadata=meta, automatic_function_calling_history=[])


def use(monkeypatch, fake: Gemini) -> Gemini:
    monkeypatch.setattr(gemini_client, "get_client", lambda: fake)
    monkeypatch.setattr(gemini_client, "_key_blocked_until", 0.0)
    return fake


def saved_today() -> dict:
    return usage._today(store.read(usage.USAGE))


# ---------- the budget ----------

def test_all_three_kinds_of_token_count_and_the_budget_stops_the_next_call(monkeypatch):
    configure(monkeypatch, daily_token_budget=CALL + 3000)
    fake = use(monkeypatch, Gemini())  # 2,000 tokens a call
    for _ in range(2):
        generate("m", "hi", None)
    assert [saved_today()[k] for k in usage.TOKEN_KINDS] == [2000, 1000, 1000]
    with pytest.raises(DailyBudget) as stopped:
        generate("m", "hi", None)
    assert fake.calls == 2 and fallback_reason(stopped.value) == "Daily AI budget reached"


def test_the_budget_is_checked_again_before_each_fallback_model(monkeypatch):
    configure(monkeypatch, daily_token_budget=2 * CALL - 1)
    slow = type("ReadTimeout", (Exception,), {})("no answer")  # may still be billed, so what was booked stays spent
    fake = use(monkeypatch, Gemini(error=slow))
    with pytest.raises(DailyBudget):
        generate("m", "hi", None)
    assert fake.calls == 1 and saved_today()["tokens_input"] >= CALL


def test_a_refused_call_costs_nothing(monkeypatch):
    configure(monkeypatch, daily_token_budget=0)
    use(monkeypatch, Gemini(error=RuntimeError("503 overloaded")))
    with pytest.raises(gemini_client.GeminiUnavailable):
        generate("m", "hi", None)
    assert store.read(usage.USAGE) == {} and usage._reserved == 0


def test_zero_means_no_budget_but_tokens_are_still_counted(monkeypatch):
    configure(monkeypatch, daily_token_budget=0)
    use(monkeypatch, Gemini(tokens=(900_000, 0, 0)))
    generate("m", "hi", None)
    generate("m", "hi", None)
    assert saved_today()["tokens_input"] == 1_800_000


def test_a_long_document_that_cannot_fit_is_not_sent(monkeypatch):
    configure(monkeypatch, daily_token_budget=60_000)
    fake = use(monkeypatch, Gemini())
    with pytest.raises(DailyBudget):
        generate("m", ["x" * 400_000], None)  # about 100,000 tokens
    assert fake.calls == 0


def test_pdf_pages_are_counted_in_the_guess():
    from google.genai import types

    pdf = (config.SAMPLES_DIR / SAMPLES["case1"][0]).read_bytes()
    part = types.Part.from_bytes(data=pdf, mime_type="application/pdf")
    assert CALL + gemini_client.TOKENS_PER_PAGE <= gemini_client._expected_tokens([part, "hi"]) < 10_000


def test_the_budget_opens_again_at_midnight_in_india(monkeypatch):
    configure(monkeypatch, daily_token_budget=CALL + 1000)
    use(monkeypatch, Gemini())
    clock = {"now": "2026-12-23T18:29:00+00:00"}  # 11:59 pm in India

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(clock["now"]).astimezone(tz)

    monkeypatch.setattr(usage, "datetime", Clock)
    generate("m", "hi", None)
    with pytest.raises(DailyBudget):
        generate("m", "hi", None)
    clock["now"] = "2026-12-23T18:30:00+00:00"  # midnight there, still the 23rd in UTC
    generate("m", "hi", None)
    assert {day: sum(d[k] for k in usage.TOKEN_KINDS) for day, d in store.read(usage.USAGE).items()} == {
        "2026-12-23": 2000, "2026-12-24": 2000}


def test_the_count_survives_a_restart(monkeypatch):
    configure(monkeypatch, daily_token_budget=CALL + 1000)
    use(monkeypatch, Gemini())
    generate("m", "hi", None)
    monkeypatch.setattr(usage, "_reserved", 0)
    monkeypatch.setattr(usage, "_unsaved", usage.Tokens())
    with pytest.raises(DailyBudget):
        generate("m", "hi", None)


def test_simultaneous_scans_cannot_overrun_the_budget(monkeypatch):
    configure(monkeypatch, daily_token_budget=5 * CALL)
    all_in = threading.Barrier(5, timeout=5)  # passes only if exactly the five that fit are running together

    class Slow(Gemini):
        def generate_content(self, **kw):
            all_in.wait()
            return super().generate_content(**kw)

    fake = use(monkeypatch, Slow(tokens=(CALL, 0, 0)))

    def scan(_):
        try:
            generate("m", "hi", None)
            return "answered"
        except DailyBudget:
            return "refused"

    with ThreadPoolExecutor(40) as pool:
        outcomes = list(pool.map(scan, range(40)))
    assert outcomes.count("answered") == 5 and outcomes.count("refused") == 35 and fake.calls == 5
    assert saved_today()["tokens_input"] == 5 * CALL and usage._reserved == 0


def test_an_answer_is_kept_and_still_counted_if_saving_the_count_fails(monkeypatch):
    configure(monkeypatch, daily_token_budget=60_000)
    use(monkeypatch, Gemini())
    write = store._write

    def full_disk(name, data):
        raise store.StoreError("full")

    monkeypatch.setattr(store, "_write", full_disk)
    assert generate("m", "hi", None).text == "ok"
    assert usage.ai_state()["tokens_today"] == 2000
    monkeypatch.setattr(store, "_write", write)
    generate("m", "hi", None)
    assert usage._tokens(saved_today()) == 4000


def test_every_lookup_turn_is_counted_with_the_real_sdk(monkeypatch):
    """The SDK reports only the last reply's tokens. Runs the real SDK against a server on this computer."""
    from google.genai import types

    def reply(part: dict, prompt: int, out: int, thinking: int) -> bytes:
        return json.dumps({"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
                           "usageMetadata": {"promptTokenCount": prompt, "candidatesTokenCount": out, "thoughtsTokenCount": thinking,
                                             "totalTokenCount": prompt + out + thinking}}).encode()

    replies = [reply({"functionCall": {"name": "look_up", "args": {"section": "420"}}}, 100, 10, 1),
               reply({"text": "done"}, 200, 20, 2)]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server's name
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(replies.pop(0))

        def log_message(self, *_):
            pass

    def look_up(section: str) -> str:
        """Look up a section."""
        return "cheating"

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        configure(monkeypatch, gemini_api_key="not-a-real-key", use_vertex=False, daily_token_budget=60_000)
        monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{server.server_port}")
        real = REAL_GET_CLIENT()
        monkeypatch.setattr(gemini_client, "get_client", lambda: real)
        resp = generate("m", "hi", types.GenerateContentConfig(tools=[look_up]))
    finally:
        server.shutdown()
        server.server_close()
    assert resp.text == "done" and resp.usage_metadata.prompt_token_count == 200 and replies == []
    assert [saved_today()[k] for k in usage.TOKEN_KINDS] == [300, 30, 3]


# ---------- the kill switch, and what still works ----------

def test_the_switch_stops_every_call_before_it_starts(monkeypatch):
    configure(monkeypatch, ai_enabled=False)
    fake = use(monkeypatch, Gemini())
    with pytest.raises(AISwitchedOff) as off:
        generate("m", "hi", None)
    assert fake.calls == 0 and fallback_reason(off.value) == "AI is switched off"


@pytest.mark.parametrize("text, on", [("true", True), ("1", True), (" ON ", True), ("false", False), ("0", False), ("flase", False)])
def test_a_typo_in_the_switch_means_off(monkeypatch, text, on):
    monkeypatch.setenv("LEXDIFF_AI_ENABLED", text)
    assert config._is_on("LEXDIFF_AI_ENABLED", "true") is on


@pytest.mark.parametrize("change, reason", [
    (dict(daily_token_budget=1), "Daily AI budget reached"), (dict(ai_enabled=False), "AI is switched off")])
def test_a_result_made_without_gemini_is_explained_and_never_cached(monkeypatch, change, reason):
    configure(monkeypatch, **change)
    fake = use(monkeypatch, Gemini())
    sample = config.SAMPLES_DIR / SAMPLES["case2"][0]
    result = analyze(sample.name, sample.read_bytes())
    assert result.assessments and result.redlines and reason in " ".join(s.detail for s in result.audit_trace)
    assert cache.get(cache.key_for(sample.read_bytes())) is None

    precedent_brief._IMPACT_CACHE.clear()
    body = client.post("/api/precedents/impact", json={"sample_id": "writ2"}).json()
    assert body["document_updates"] and reason in " ".join(s["detail"] for s in body["audit_trace"])
    assert precedent_brief._IMPACT_CACHE == {}

    assert law_diff.explain("IPC", "420")["model"] == "curated data" and law_diff._EXPLAIN_CACHE == {}
    assert fake.calls == 0


@pytest.mark.parametrize("change", [dict(daily_token_budget=1), dict(ai_enabled=False)])
@pytest.mark.parametrize("sample", SAMPLES)
def test_bundled_samples_still_load_from_the_seed_cache(monkeypatch, sample, change):
    configure(monkeypatch, **change)
    fake = use(monkeypatch, Gemini())
    monkeypatch.setattr(cache, "SEED_CACHE_DIR", config.SEED_CACHE_DIR)
    body = client.post(f"/api/analyze/sample/{sample}").json()
    assert body["cached"] is True and body["assessments"] and fake.calls == 0


def test_health_shows_the_state_and_never_fails(monkeypatch):
    def state():
        r = client.get("/api/health")
        assert r.status_code == 200 and r.json()["status"] == "ok"
        return r.json()["ai"]["state"]

    assert state() == "on"
    configure(monkeypatch, daily_token_budget=1)
    assert state() == "paused: daily AI budget reached"
    configure(monkeypatch, ai_enabled=False)
    assert state() == "switched off"
    configure(monkeypatch)
    store.path_of(usage.USAGE).parent.mkdir(parents=True, exist_ok=True)
    store.path_of(usage.USAGE).write_text("{broken")
    assert state() == "paused: usage cannot be counted"


# ---------- per visitor ----------

def explain(address: str) -> int:
    return client.get("/api/law/IPC/420/explain", headers={"X-Forwarded-For": address}).status_code


def test_each_visitor_has_their_own_limit(monkeypatch):
    configure(monkeypatch, rate_limit_per_minute=3)
    assert [explain("1.1.1.1") for _ in range(5)] == [200, 200, 200, 429, 429]
    assert explain("2.2.2.2") == 200
    refused = client.get("/api/law/IPC/420/explain", headers={"X-Forwarded-For": "1.1.1.1"})
    assert "Please try again in" in refused.json()["detail"] and 0 < int(refused.headers["retry-after"]) <= 61


def test_the_limit_lifts_after_a_minute(monkeypatch):
    configure(monkeypatch, rate_limit_per_minute=1)
    now = {"t": 1000.0}
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now["t"])
    limiter = ratelimit.RateLimiter()
    assert limiter.wait_for("a", 1) == 0 and limiter.wait_for("a", 1) > 0
    now["t"] += 60
    assert limiter.wait_for("a", 1) == 0


def test_all_four_endpoints_are_limited_separately_and_the_rest_are_not(monkeypatch):
    configure(monkeypatch, rate_limit_per_minute=1)
    calls = [lambda: client.post("/api/analyze", files={"file": ("a.txt", b"x")}), lambda: client.post("/api/analyze/sample/nope"),
             lambda: client.post("/api/precedents/impact", json={"sample_id": "nope"}), lambda: client.get("/api/law/IPC/420/explain")]
    assert [call().status_code for call in calls] == [401, 404, 404, 200]
    assert [call().status_code for call in calls] == [429] * 4
    assert {client.get(path).status_code for path in ("/api/health", "/api/samples", "/api/law/IPC/420") for _ in range(3)} == {200}


def test_zero_switches_the_visitor_limit_off(monkeypatch):
    configure(monkeypatch, rate_limit_per_minute=0)
    assert {explain("1.1.1.1") for _ in range(30)} == {200}


def test_through_hosting_the_visitor_counts_and_not_the_changing_relay(monkeypatch):
    """Found on the live site: Hosting adds a different relay each time, so counting the last entry never reached the limit."""
    configure(monkeypatch, rate_limit_per_minute=2)
    assert [explain(f"1.1.1.1, 9.9.9.{relay}") for relay in range(4)] == [200, 200, 429, 429]
    assert explain("2.2.2.2, 9.9.9.0") == 200


def test_typing_a_new_address_each_time_still_meets_a_limit(monkeypatch):
    configure(monkeypatch, rate_limit_per_minute=2)
    allowed = ratelimit.SHARED * 2
    assert [explain(f"6.6.6.{n}, 1.1.1.1") for n in range(allowed + 2)] == [200] * allowed + [429] * 2


def test_a_refused_visitor_does_not_use_up_the_relay_for_others(monkeypatch):
    configure(monkeypatch, rate_limit_per_minute=1)
    assert [explain("1.1.1.1, 9.9.9.9") for _ in range(20)].count(200) == 1
    assert explain("2.2.2.2, 9.9.9.9") == 200


@pytest.mark.parametrize("header, hops, expected", [
    ("1.1.1.1, 2.2.2.2, 3.3.3.3", 1, "3.3.3.3"), ("1.1.1.1, 2.2.2.2, 3.3.3.3", 2, "2.2.2.2"),
    ("1.1.1.1", 2, "1.1.1.1"), ("", 1, "10.0.0.9"), ("1.1.1.1", 0, "10.0.0.9"),
    ("2001:db8:1:2:aaaa::1", 1, "2001:db8:1:2::/64"),  # one home can use any address in its /64
])
def test_the_visitor_is_counted_from_the_trusted_end(monkeypatch, header, hops, expected):
    from starlette.requests import Request

    configure(monkeypatch, trusted_hops=hops)
    scope = {"type": "http", "headers": [(b"x-forwarded-for", header.encode())] if header else [], "client": ("10.0.0.9", 1)}
    assert ratelimit.visitor(Request(scope)) == expected


def test_only_the_number_of_hops_is_logged(monkeypatch, caplog):
    with caplog.at_level("INFO", logger="app.ratelimit"):
        explain("9.8.7.6, 5.4.3.2")
    lines = [r.getMessage() for r in caplog.records if r.name == "app.ratelimit"]
    assert lines == ["limited endpoint=explain forwarded_hops=2"]


def test_made_up_addresses_cannot_fill_the_memory(monkeypatch):
    monkeypatch.setattr(ratelimit, "MAX_VISITORS", 3)
    limiter = ratelimit.RateLimiter()
    for n in range(50):
        limiter.wait_for(str(n), 1)
    assert len(limiter._seen) == 3
