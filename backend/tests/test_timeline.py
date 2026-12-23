"""The section timeline: legislation and court events decide a citation together.

Real records come from data/law_events.csv; rules with no real record yet use small made-up events.
"""
import io
import re
from dataclasses import replace
from datetime import date
from pathlib import Path

import docx
import pytest
from fastapi.testclient import TestClient

from app import applicability, law_diff
from app.applicability import assess_citation
from app.data_store import (
    EVENT_TYPES,
    LawEvent,
    LawIndex,
    event_from_dict,
    find_judgment,
    load_csv,
    normalize_act,
    precedent_records,
    state_code,
)
from app.export_docx import replacement_text
from app.lookup import lookup_section
from app.main import app
from app.models import ExtractedCase, Status
from app.pipeline import analyze
from app.precedent_brief import unknown_citations
from app.precedent_engine import binding_status

INDEX = load_csv()
client = TestClient(app)
AFTER = dict(offence_date=date(2024, 8, 18), fir_date=date(2024, 8, 20), filing_date=date(2024, 10, 10))


def case(state="Maharashtra", **kw) -> ExtractedCase:
    return ExtractedCase(state=state, **kw)


def event(**kw):
    base = dict(event_id="t", act="Test Act", section="5", event_type="Enacted", event_date="2000-01-01", law_type="substantive",
                instrument="Test Act, 2000", key_delta="Test change.", verified="true")
    return event_from_dict(base | kw)


def signed_off(monkeypatch, *event_ids: str) -> LawIndex:
    """The real data as it will look once a lawyer has verified these events and their judgments."""
    real = find_judgment
    monkeypatch.setattr(applicability, "find_judgment", lambda jid: (real(jid) or {}) | {"verified": True})
    return LawIndex([replace(e, verified=True) if e.event_id in event_ids else e for e in INDEX.events])


# ---------- the data itself ----------

def test_every_event_is_complete_and_court_events_have_a_judgment():
    assert len({e.event_id for e in INDEX.events}) == len(INDEX.events)
    for e in INDEX.events:
        assert e.event_type in EVENT_TYPES and e.sources and e.instrument and e.key_delta, e.event_id
        if e.is_court:
            assert find_judgment(e.judgment_id)["decision_date"] == e.event_date.isoformat(), e.event_id


def test_bigquery_loader_uses_the_same_columns_in_the_same_order():
    root = Path(__file__).resolve().parents[2]
    header = (root / "data/law_events.csv").read_text(encoding="utf-8").splitlines()[0].split(",")
    schema = re.search(r"^\s+(event_id:\S+)$", (root / "deploy/load_bigquery.sh").read_text(), re.M).group(1)
    assert [c.split(":")[0] for c in schema.split(",")] == header == list(LawEvent.__dataclass_fields__)


def test_unknown_event_type_is_rejected():
    with pytest.raises(ValueError, match="Unknown event_type"):
        event(event_type="Vanished")


def test_names():
    assert state_code("Uttar Pradesh") == "UP" and state_code("up") == "UP" and state_code("Atlantis") is None and state_code(None) is None
    assert normalize_act("Information Technology Act, 2000") == "IT Act" and normalize_act("Credit Act, 1999") == "Credit Act, 1999"


def test_section_history_judgments_stay_out_of_precedent_impact():
    assert {j["id"] for j in precedent_records()} == {"sc_prakruthi_jain_2026", "bom_aniruddha_gursal_2026"}
    assert unknown_citations("As held in Shreya Singhal v. Union of India")  # the brief must still not cite it


# ---------- precedent ----------

@pytest.mark.parametrize("facts", [dict(offence_date=date(2014, 3, 1)), dict(offence_date=date(2023, 1, 1)), {}])
def test_66a_is_struck_down_whatever_the_dates_once_signed_off(monkeypatch, facts):
    index = signed_off(monkeypatch, "it-act-66a-struck-down")
    a = assess_citation("Information Technology Act, 2000", "66A", case(**facts), index)
    assert a.status == Status.STRUCK_DOWN and "Shreya Singhal" in a.reason and a.court_label == "Struck down"


def test_unverified_strike_down_needs_review_but_says_what_happened():
    a = assess_citation("IT Act", "66A", case(offence_date=date(2014, 3, 1)), INDEX)
    assert a.status == Status.NEEDS_REVIEW and a.court_label == "Struck down"
    assert "Do not rely" in a.reason and "Awaiting lawyer sign-off" in a.court_note


def test_377_keeps_two_labels_once_signed_off(monkeypatch):
    old = case(offence_date=date(2017, 3, 1))  # before the ruling: it still reaches back
    assert assess_citation("IPC", "377", old, INDEX).status == Status.NEEDS_REVIEW
    a = assess_citation("IPC", "377", old, signed_off(monkeypatch, "ipc-377-read-down"))
    assert a.status == Status.OLD_LAW_APPLIES and a.court_label == "Read down" and "Navtej" in a.court_note


def test_377_after_repeal_is_simply_repealed():
    a = assess_citation("IPC", "377", case(**AFTER), INDEX)
    assert a.status == Status.REPEALED and a.court_label is None


def ruling(monkeypatch, event_type, level="SC", state=None, **kw) -> LawIndex:
    record = {"case_title": "A v. B", "court": "Test High Court", "court_level": level, "state": state, "verified": True}
    monkeypatch.setattr(applicability, "find_judgment", lambda _: record)
    return LawIndex([event(), event(event_id="c", event_type=event_type, event_date="2015-06-01", judgment_id="x", **kw)])


@pytest.mark.parametrize("state, status", [("Kerala", Status.STRUCK_DOWN), ("Bihar", Status.NEEDS_REVIEW), (None, Status.NEEDS_REVIEW)])
def test_high_court_strike_down_binds_only_its_own_state(monkeypatch, state, status):
    index = ruling(monkeypatch, "Struck down", "HC", "Kerala")
    assert assess_citation("Test Act", "5", case(state, offence_date=date(2020, 1, 1)), index).status == status


def test_ruling_limited_to_later_facts(monkeypatch):
    index = ruling(monkeypatch, "Struck down", applies_to="from_judgment")
    assert assess_citation("Test Act", "5", case(offence_date=date(2014, 1, 1)), index).status == Status.VALID
    assert assess_citation("Test Act", "5", case(offence_date=date(2016, 1, 1)), index).status == Status.STRUCK_DOWN
    assert assess_citation("Test Act", "5", case(), index).status == Status.NEEDS_REVIEW


def test_stay_needs_review_until_it_ends(monkeypatch):
    facts = case(offence_date=date(2020, 1, 1))
    assert assess_citation("Test Act", "5", facts, ruling(monkeypatch, "Stayed")).status == Status.NEEDS_REVIEW
    assert assess_citation("Test Act", "5", facts, ruling(monkeypatch, "Stayed", end_date="2016-01-01")).status == Status.VALID


# ---------- legislation ----------

def test_bns_106_2_is_not_in_force(monkeypatch):
    assert assess_citation("BNS", "106(2)", case(**AFTER), INDEX).status == Status.NEEDS_REVIEW
    a = assess_citation("BNS", "106(2)", case(**AFTER), signed_off(monkeypatch, "bns-106-2-not-in-force"))
    assert a.status == Status.NOT_IN_FORCE and "not in force" in a.reason


@pytest.mark.parametrize("act, section", [("CrPC", "438"), ("BNSS", "482")])
def test_up_changes_to_anticipatory_bail_matter_only_in_up(act, section):
    up = assess_citation(act, section, case("Uttar Pradesh", **AFTER), INDEX)
    assert up.status == Status.NEEDS_REVIEW and "Raman Sahni" in up.state_note
    assert assess_citation(act, section, case("Maharashtra", **AFTER), INDEX).status in (Status.RENUMBERED, Status.VALID)
    assert assess_citation(act, section, case(None, **AFTER), INDEX).status == Status.NEEDS_REVIEW


def test_contested_event_needs_review_even_when_signed_off(monkeypatch):
    index = signed_off(monkeypatch, "crpc-438-up-restored", "crpc-438-up-limits-ended")
    assert assess_citation("CrPC", "438", case("Uttar Pradesh", **AFTER), index).status == Status.NEEDS_REVIEW
    settled = assess_citation("CrPC", "438", case("Uttar Pradesh", filing_date=date(2022, 1, 1)), index)
    assert settled.status == Status.OLD_LAW_APPLIES and "438(6)" in settled.state_note


@pytest.mark.parametrize("day, status, expected", [
    (date(2010, 1, 1), Status.VALID, None),               # before the amendment
    (date(2013, 1, 1), Status.VALID, "Amendment Act"),    # amended text
    (date(1999, 1, 1), Status.NEEDS_REVIEW, "Art. 20(1)"),  # before the section existed
])
def test_amended_section_uses_the_version_in_force_on_the_date(day, status, expected):
    index = LawIndex([event(), event(event_id="am", event_type="Amended", event_date="2012-01-01", instrument="Amendment Act, 2012")])
    a = assess_citation("Test Act", "5", case(offence_date=day), index)
    assert a.status == status and (expected is None or expected in a.reason)
    across = case(offence_date=date(2011, 12, 1), offence_end_date=date(2012, 2, 1))
    assert assess_citation("Test Act", "5", across, index).status == Status.NEEDS_REVIEW


def test_lapsed_ordinance_only_governs_while_it_lasted():
    ordinance = event(event_id="o", event_type="Ordinance", event_date="2012-01-01", end_date="2012-07-01", instrument="Ordinance 1")
    index = LawIndex([event(), ordinance])
    assert "Ordinance 1" in assess_citation("Test Act", "5", case(offence_date=date(2012, 3, 1)), index).reason
    assert "Ordinance 1" not in assess_citation("Test Act", "5", case(offence_date=date(2012, 8, 1)), index).reason


def test_transition_date_comes_from_the_data_not_the_code():
    index = LawIndex([event(event_type="Replaced", event_date="2030-01-01", successor_act="New Act", successor_section="9",
                            change_category="Renumbered")])
    assert assess_citation("Test Act", "5", case(offence_date=date(2029, 1, 1)), index).status == Status.OLD_LAW_APPLIES
    assert assess_citation("Test Act", "5", case(offence_date=date(2030, 1, 1)), index).status == Status.RENUMBERED


def test_lighter_new_law_is_flagged_for_old_offences_only():
    assert "lighter" in assess_citation("IPC", "379", case(offence_date=date(2023, 1, 1)), INDEX).benefit_note
    assert assess_citation("IPC", "406", case(offence_date=date(2023, 1, 1)), INDEX).benefit_note is None  # penalty went up
    assert assess_citation("IPC", "379", case(**AFTER), INDEX).benefit_note is None


# ---------- what the lawyer and Gemini see ----------

def test_dead_sections_are_never_safe_to_cite():
    assert ("IT Act", "66A") not in INDEX.known_provisions() and ("BNS", "106(2)") not in INDEX.known_provisions()
    assert lookup_section("BNS", "106(2)")["found"] is False
    assert "Navtej" in lookup_section("IPC", "377")["court_rulings"][0]


def test_history_joins_both_pillars_and_hides_other_states():
    assert [(h["type"], h["pillar"]) for h in law_diff.history("IPC", "377")] == [("Read down", "Precedent"), ("Repealed", "Legislation")]
    assert {h["state"] for h in law_diff.history("CrPC", "438", "Maharashtra")} == {None, "Maharashtra"}
    assert not [h for h in law_diff.history("CrPC", "438", "Kerala") if h["state"]]
    assert len([h for h in law_diff.history("BNSS", "482", "Uttar Pradesh") if h["state"] == "Uttar Pradesh"]) == 2


def test_api_law_with_timeline():
    body = client.get("/api/law/IT Act/66A").json()
    assert body["new"] is None and body["change_category"] == "Struck down" and body["verified"] is False
    assert [h["type"] for h in body["timeline"]] == ["Enacted", "Struck down"]
    states = {h["state"] for h in client.get("/api/law/CrPC/438", params={"state": "Uttar Pradesh"}).json()["timeline"]}
    assert states == {None, "Uttar Pradesh"}


def test_66a_document_end_to_end_with_report():
    text = ("The FIR under Section 66A of the Information Technology Act, 2000. The offence took place on 3 May 2014. "
            "Filed on 10 October 2024.")
    result = analyze("ita.txt", text.encode(), use_cache=False)
    assert result.assessments[0].court_label == "Struck down" and not result.redlines
    assert any("IT Act 66A" in w and "Do not rely" in w for w in result.warnings)
    assessments = [a.model_dump(mode="json") for a in result.assessments]
    r = client.post("/api/export", json={"title": "ita", "assessments": assessments, "accepted": []})
    d = docx.Document(io.BytesIO(r.content))
    cells = "\n".join(c.text for t in d.tables for row in t.rows for c in row.cells)
    assert "Section history" in [p.text for p in d.paragraphs] and "Court: Struck down" in cells and "2015-03-24" in cells


# ---------- sub-sections, and the report's Replacement column ----------

def test_whole_new_section_is_valid_when_only_its_subsections_are_recorded():
    a = assess_citation("BNS", "318", case(**AFTER), INDEX)
    assert a.status == Status.VALID and "318(4)" in a.reason and "exact sub-section" in a.reason
    assert assess_citation("BNS", "106(2)", case(**AFTER), INDEX).status == Status.NEEDS_REVIEW  # never vouched for by 106(1)


def test_old_subsection_uses_the_whole_section_but_never_picks_its_new_number():
    before = assess_citation("IPC", "376(2)(n)", case(offence_date=date(2023, 1, 1)), INDEX)
    after = assess_citation("IPC", "376(2)(n)", case(**AFTER), INDEX)
    assert before.status == Status.OLD_LAW_APPLIES and before.section.lower() == "376(2)(n)"
    assert after.status == Status.NEEDS_REVIEW and "as a whole" in after.reason


@pytest.mark.parametrize("act, section, facts, expected", [
    ("IPC", "420", dict(offence_date=date(2023, 1, 1)), "None: keep IPC 420"),  # used to name BNS 318(4)
    ("IPC", "420", AFTER, "BNS 318(4)"),
    ("IPC", "377", AFTER, "None: no equivalent"),
    ("IPC", "420", {}, "Undecided: see reason"),
    ("IT Act", "66A", dict(offence_date=date(2014, 1, 1)), "None: do not cite"),
    ("Constitution", "Article 226", AFTER, "None needed"),
])
def test_report_replacement_matches_the_status(act, section, facts, expected):
    assert replacement_text(assess_citation(act, section, case(**facts), INDEX)) == expected


# ---------- Maharashtra's own section 438 ----------

def test_maharashtra_section_438_for_older_cases_waits_for_sign_off(monkeypatch):
    old = case(filing_date=date(2022, 1, 1))
    a = assess_citation("CrPC", "438", old, INDEX)
    assert a.status == Status.NEEDS_REVIEW and "Maharashtra has its own version" in a.reason
    a = assess_citation("CrPC", "438", old, signed_off(monkeypatch, "crpc-438-mh-amended"))
    assert a.status == Status.OLD_LAW_APPLIES and "seven days" in a.state_note
    assert assess_citation("CrPC", "438", case("Kerala", filing_date=date(2022, 1, 1)), INDEX).state_note is None
    assert assess_citation("CrPC", "438", case(filing_date=date(1990, 1, 1)), INDEX).status == Status.OLD_LAW_APPLIES


@pytest.mark.parametrize("act, section, status", [("CrPC", "438", Status.RENUMBERED), ("BNSS", "482", Status.VALID)])
def test_maharashtra_change_is_a_note_once_the_new_code_applies(act, section, status):
    a = assess_citation(act, section, case(**AFTER), INDEX)
    assert a.status == status and "Maharashtra had its own version of CrPC 438" in a.state_note


def test_pending_fir_reason_separates_the_investigation_from_a_fresh_bail_application():
    a = assess_citation("CrPC", "438", case(fir_date=date(2024, 6, 14), filing_date=date(2024, 7, 6)), INDEX)
    assert a.status == Status.NEEDS_REVIEW
    assert "Chowgule" in a.reason and "investigation stays under the CrPC, but an anticipatory bail application" in a.reason


# ---------- sections whose story needs a court event: IPC 124A, 303, 309, 497 ----------

@pytest.mark.parametrize("section, label, words", [
    ("124A", "Stayed", "Vombatkere"), ("303", "Struck down", "Mithu"), ("497", "Struck down", "Joseph Shine")])
def test_court_rulings_reach_older_facts(section, label, words):
    a = assess_citation("IPC", section, case(offence_date=date(2020, 2, 10), filing_date=date(2021, 1, 1)), INDEX)
    assert a.status == Status.NEEDS_REVIEW and a.court_label == label and words in a.reason


def test_sections_struck_down_once_signed_off(monkeypatch):
    index = signed_off(monkeypatch, "ipc-303-struck-down", "ipc-497-struck-down")
    for section in ("303", "497"):
        assert assess_citation("IPC", section, case(offence_date=date(2020, 2, 10)), index).status == Status.STRUCK_DOWN


def test_309_is_treated_as_valid_because_the_1994_ruling_was_reversed():
    a = assess_citation("IPC", "309", case(offence_date=date(2020, 2, 10)), INDEX)
    assert a.status == Status.OLD_LAW_APPLIES and a.court_label is None


@pytest.mark.parametrize("section", ["124A", "309", "497"])
def test_dropped_sections_have_no_equivalent_in_the_new_code(section):
    a = assess_citation("IPC", section, case(**AFTER), INDEX)
    assert a.status == Status.REPEALED and a.new_section is None


def test_303_moves_to_bns_104_with_a_note_about_the_ruling():
    a = assess_citation("IPC", "303", case(**AFTER), INDEX)
    assert (a.status, a.new_section) == (Status.CHANGED, "104") and "Mithu" in a.court_note


# ---------- lighter penalties, State law, shared High Courts ----------

@pytest.mark.parametrize("section, words", [
    ("324", "limit of Rs 20,000"), ("294", "limit of Rs 1,000"), ("193", "Rs 10,000"), ("291", "Rs 5,000"), ("303", ""),
    ("427", "under Rs 20,000"), ("152", "threats and attempts"), ("168", "ommunity service"), ("174A", "ommunity service"),
])
def test_lighter_new_penalty_is_flagged(section, words):
    a = assess_citation("IPC", section, case(offence_date=date(2024, 1, 1)), INDEX)
    assert INDEX.transition("IPC", section).penalty_change == "lighter"
    if a.status == Status.OLD_LAW_APPLIES:
        assert a.benefit_note and words in a.benefit_note
    after = assess_citation("IPC", section, case(offence_date=date(2024, 8, 1)), INDEX)
    assert after.benefit_note is None


def test_a_new_limit_on_an_unlimited_fine_is_never_called_a_rise():
    """Regression: IPC 324 had no limit on the fine, so the BNS limit of Rs 20,000 was wrongly recorded as heavier."""
    row = INDEX.transition("IPC", "324")
    assert row.penalty_change == "lighter" and "raised" not in row.key_delta + row.text_after


def test_section_not_in_force_in_one_state_is_not_reported_elsewhere():
    index = LawIndex([*INDEX.events, event(event_id="s", act="BNS", section="304", event_type="Not in force", event_date="2025-04-01",
                                           jurisdiction="BR", title="Snatching")])
    facts = dict(offence_date=date(2025, 6, 1))
    assert "not in force" not in assess_citation("BNS", "304", case("Kerala", **facts), index).reason
    assert "Bihar" in assess_citation("BNS", "304", case("Bihar", **facts), index).state_note


@pytest.mark.parametrize("court_state, case_state, expected", [
    ("Maharashtra", "Goa", "BINDING_HC"), ("Punjab", "Haryana", "BINDING_HC"), ("Delhi", "Kerala", "PERSUASIVE_ONLY"),
    ("Delhi", None, "PERSUASIVE_ONLY"), (None, None, "PERSUASIVE_ONLY"),
])
def test_a_high_court_binds_every_state_it_serves(court_state, case_state, expected):
    assert binding_status("HC", court_state, case_state) == expected
