"""Is a cited judgment still good law?"""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.data_store import base_treatments
from app.goodlaw import check_text, search
from app.main import app

client = TestClient(app)


def ids(text: str) -> list[str]:
    return [w.id for w in check_text(text).warnings]


def test_records_are_complete_and_unsigned():
    records = base_treatments()
    assert len({t["id"] for t in records}) == len(records)
    for t in records:
        assert t["verified"] is False and t["names"] and t["point"] and t["by"]["source_url"].startswith("https://"), t["id"]
        assert date.fromisoformat(t["by"]["date"]) <= date.today()
        assert ids(t["case_title"]) and all(t["id"] in ids(c) for c in t["citations"]), t["id"]


@pytest.mark.parametrize("text", [
    "Salauddin Abdulsamad Shaikh vs. State of Maharashtra", "SALAUDDIN  ABDULSAMAD\nSHAIKH",
    "reported in 1996 (1) SCC 667", "(1996) 1 S.C.C. 667"])
def test_different_ways_of_writing_a_citation(text):
    assert ids(text) == ["salauddin-overruled"]


@pytest.mark.parametrize("text", [
    "Ramesh v. Revathi", "Rajesh Sharma v. State of Bihar", "(1996) 1 SCC 6670", "(2014) 1 SCC 11", "M.P. Sharma v. Union of India",
    "Section 377 of the Indian Penal Code"])
def test_similar_names_and_numbers_do_not_match(text):
    assert ids(text) == []


@pytest.mark.parametrize("text", [
    "Arup Bhuyan v. State of Assam, 2023", "Vanashakti v. Union of India, 2026 INSC 761", "Mohan Lal v. State of Rajasthan",
    "Venture Global Engineering v. Satyam Computer Services (2010) 8 SCC 660", "Rajesh v. State of Haryana", "Prakash v. State",
    "Devender Pal Singh Bhullar v. State (NCT of Delhi) (2002) 5 SCC 234", "N.N. Global Mercantile v. Indo Unique Flame (2021) 4 SCC 379"])
def test_other_rulings_with_the_same_parties_do_not_match(text):
    assert ids(text) == []


@pytest.mark.parametrize("text, found", [
    ("Arup Bhuyan v. State of Assam, (2011) 3 SCC 377", "arup-bhuyan-2011-incorrect"),
    ("Vanashakti v. Union of India, 2025 INSC 718", "vanashakti-2025-recalled"),
    ("State of Madhya Pradesh vs. Rustam & Ors., 1995 Supp (3) SCC 221", "rustam-per-incuriam"),
    ("Synthetics & Chemicals Ltd. v. State of Uttar Pradesh", "synthetics-overruled"),
    ("S.R. Batra & Anr. v. Smt. Taruna Batra", "batra-incorrect")])
def test_newer_records_are_found(text, found):
    assert ids(text) == [found]


def test_a_ruling_overruled_for_the_future_says_so():
    w = check_text("Bhatia International v. Bulk Trading S.A., (2002) 4 SCC 105").warnings[0]
    assert w.effect == "Overruled for the future only" and "6 September 2012" in w.point


def test_a_link_to_a_judgment_that_only_quotes_the_ruling_is_marked():
    assert check_text("(2008) 4 SCC 54").warnings[0].source_is_quote is True
    assert check_text("(1996) 1 SCC 667").warnings[0].source_is_quote is False


def test_name_only_match_is_flagged_as_uncertain():
    assert check_text("Kharak Singh v. State of U.P.").warnings[0].name_only is True
    assert check_text("Kharak Singh v. State of U.P., (1964) 1 SCR 332").warnings[0].name_only is False


def test_says_when_the_document_is_older_or_already_cites_the_later_ruling():
    text = "Salauddin Abdulsamad Shaikh v. State of Maharashtra (1996) 1 SCC 667, overruled in Sushila Aggarwal v. State (NCT of Delhi)"
    w = check_text(text, "Maharashtra", date(2019, 1, 1)).warnings[0]
    assert w.later_case_cited and w.decided_after_document and "Article 141" in w.weight
    w = check_text("(1996) 1 SCC 667", None, date(2024, 1, 1)).warnings[0]
    assert not w.later_case_cited and not w.decided_after_document


def test_unknown_citations_are_listed_not_cleared():
    r = check_text("Arnesh Kumar v. State of Bihar, (2014) 8 SCC 273; AIR 1980 SC 1632; 2023 INSC 1; (2020) 5 SCC 1")
    assert r.warnings == [] and r.unchecked == ["(2014) 8 SCC 273", "AIR 1980 SC 1632", "2023 INSC 1"]


def test_search_finds_part_of_a_name():
    assert [w.id for w in search("koushal").warnings] == ["koushal-overruled"]
    assert search("Lalita Kumari").warnings == []
    assert client.get("/api/authorities", params={"q": "ADM Jabalpur"}).json()["warnings"][0]["effect"] == "Overruled"
    assert client.get("/api/authorities", params={"q": "ab"}).status_code == 422


@pytest.mark.usefixtures("signed_in")
def test_a_scan_reports_overruled_judgments_and_cached_results_get_them_too():
    text = b"Section 438 of the Code of Criminal Procedure, 1973. Reliance is placed on (1996) 1 SCC 667 and (2014) 8 SCC 273."
    body = client.post("/api/analyze", files={"file": ("a.txt", text)}).json()["authorities"]
    assert body["warnings"][0]["id"] == "salauddin-overruled" and body["unchecked"] == ["(2014) 8 SCC 273"]
    assert client.post("/api/analyze/sample/writ2").json()["authorities"]["warnings"][0]["id"] == "sushant-rohilla-stayed"
