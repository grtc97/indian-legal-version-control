"""Update agent: what it finds, what stops a draft, and that only a person's approval changes the law data. No network, no Gemini."""
import base64
import json
import shutil
import threading
import time
from datetime import date
from types import SimpleNamespace

import pytest

from app import timed_read, updates
from app.applicability import assess_citation
from app.config import DATA_DIR
from app.data_store import load_csv
from app.models import ExtractedCase, Status
from app.updates import DraftEvent, Queue
from scripts import update_agent

ACT_TEXT = ("THE INFORMATION TECHNOLOGY (AMENDMENT) ACT, 2026. It shall come into force on the 1st day of March, 2026. "
            "2. In section 67C of the Information Technology Act, 2000, in sub-section (2), for the words \u201cthree years\u201d, "
            "the words \u201cfive years\u201d shall be substituted. ") + "Statement. " * 20
ACT = {"url": "https://prsindia.org/files/a.pdf", "kind": "act", "title": "The IT (Amendment) Act, 2026", "day": "",
       "effect": "changes", "read": False}
RULING = {"url": "https://www.sci.gov.in/view-pdf/?diary_no=1", "kind": "ruling",
          "title": "A v. Union of India W.P.(C) No. 7/2026", "day": "2026-05-04", "effect": "changes", "read": False}
GOOD = dict(act="IT Act", section="67C", event_type="Amended", event_date="2026-03-01",
            date_quote="come into force on the 1st day of March, 2026",
            quote="In section 67C of the Information Technology Act, 2000, in sub-section (2)", title="Keeping information",
            text_before="Up to three years.", text_after="Up to five years.", key_delta="Maximum term raised from 3 to 5 years.")
INDEX = load_csv()


@pytest.fixture
def data(tmp_path, monkeypatch):
    for name in ("law_events.csv", "judgments.json"):
        shutil.copy(DATA_DIR / name, tmp_path / name)
    monkeypatch.setattr(updates, "queue_path", lambda: tmp_path / "update_queue.json")
    return tmp_path


def gemini_says(monkeypatch, *events: dict) -> None:
    answer = SimpleNamespace(text="```json\n" + json.dumps({"events": events}) + "\n```")
    monkeypatch.setattr("app.gemini_client.generate", lambda *a, **k: answer)


def queued(monkeypatch, doc: dict, text: str, *events: dict) -> tuple[Queue, str]:
    gemini_says(monkeypatch, *events)
    queue = Queue(documents={doc["url"]: doc})
    return queue, updates.read(queue, doc, text, INDEX)[0]["id"]


# ---------- find ----------

def test_only_a_change_to_a_tracked_act_counts():
    assert updates.classify(ACT_TEXT, "act") == "changes"
    borrowed = ("In section 6 of the Cattle Act, for the words \u201cthe Indian Penal Code\u201d, the words "
                "\u201csection 2 of the Bharatiya Nyaya Sanhita, 2023\u201d shall be substituted. ") * 3
    assert updates.classify(borrowed, "act") == "mentions"
    assert updates.classify("The Ports Act is amended. " * 20, "act") == "nothing"
    assert updates.classify("", "act") == "unreadable"
    ruling = "Section 66A of the Information Technology Act, 2000 is struck down as unconstitutional. " * 4
    assert updates.classify(ruling, "ruling") == "changes"


def test_listing_pages_are_parsed():
    acts = updates.parse_acts('<a href="/files/bills_acts/acts_parliament/2026/A_(B)_Act.pdf"><b>The A &amp; B Act</b></a>'
                              '<a href="/files/bills_acts/acts_parliament/2019/Old.pdf">Old</a>', since=2026)
    assert [(a.title, a.url) for a in acts] == [
        ("The A & B Act", "https://prsindia.org/files/bills_acts/acts_parliament/2026/A_(B)_Act.pdf")]
    row = ('<tr><td>1</td><td>04-05-2026</td><td>A vs B Crl.A. No. 1/2026</td><td>Bail</td>'
           '<td><a href="https://www.sci.gov.in/view-pdf/?diary_no=1&amp;type=j">View Judgment</a></td><td>Summary text</td></tr>')
    ruling = updates.parse_rulings(row, since=2026)[0]
    assert (ruling.day, ruling.url) == ("2026-05-04", "https://www.sci.gov.in/view-pdf/?diary_no=1&type=j")
    assert "Summary text" in ruling.text


@pytest.mark.parametrize("url, ok", [
    ("https://www.sci.gov.in/x", True), ("https://prsindia.org/x", True), ("http://www.sci.gov.in/x", False),
    ("https://sci.gov.in.evil.com/x", False), ("https://evilprsindia.org/x", False), ("https://prsindia.org@evil.com/x", False),
])
def test_only_official_https_sources(url, ok):
    assert updates.is_official(url) is ok


def test_a_page_that_lists_nothing_is_reported_not_ignored(monkeypatch):
    monkeypatch.setattr(updates, "fetch", lambda url: b"<html>new layout</html>")
    assert updates.find(Queue(), 2026) == ([], list(updates.SOURCES))


def test_state_acts_carry_their_state():
    link = '<a href="/files/bills_acts/acts_states/{}/2026/Act{}of2026.pdf" title="The {} Act &amp; Rules, 2026">x</a>'
    page = link.format("andhra-pradesh", 1, "AP") + link.format("atlantis", 2, "Atlantis")
    assert [(d.title, d.state, d.kind) for d in updates.parse_state_acts(page)] == [("The AP Act & Rules, 2026", "AP", "act")]


def test_delhi_list_keeps_writs_only():
    row = ('<tr><td>1</td><td>{}</td><td>23 Dec 2026</td><td>A</td><td>STATE &amp; ANR.</td>'
           '<td><a href="https://delhihighcourt.nic.in/app/showFileJudgment/{}.pdf">Download</a></td></tr>')
    page = row.format("W.P.(CRL) - 3993/2026", 1) + row.format("BAIL APPLN. - 7/2026", 2)
    found = updates.parse_delhi(page, 2026)
    assert [(d.title, d.day, d.state) for d in found] == [("A v. STATE & ANR., W.P.(CRL) 3993/2026", "2026-12-23", "DL")]
    assert updates.parse_delhi(page, 2027) == []


@pytest.mark.parametrize("name, folder, url", [
    ("1_4.pdf", "orders/2026", "https://hckinfo.keralacourts.in/digicourt/orders/2026/1_4.pdf"),
    ("../../x.pdf", "orders/2026", None), ("1_4.pdf", "../admin", None),
])
def test_kerala_file_names_are_decoded_and_checked(name, folder, url):
    token, lookup = (base64.b64encode(x.encode()).decode() for x in (name, folder))
    page = (f"<tr><td>1</td><td>Crl.MC 7742/2026</td><td>14-10-2026</td><td><a onclick=\"viewordercitation('{token}','{lookup}','x','1')\">"
            "VIEW</a></td></tr>")
    assert [(d.url, d.day, d.state) for d in updates.parse_kerala(page, 0)] == ([(url, "2026-10-14", "KL")] if url else [])


def test_allahabad_list_leaves_out_other_courts():
    record = {"court_type": "HC", "court_bench": "Lucknow", "case_no": "WRIC/1/2026", "judgment_date": "2026-04-30",
              "document_url": "document/" + "a" * 64}
    others = [{**record, "court_type": "SC", "court_bench": ""}, {**record, "document_url": "https://evil.example/x"}]
    found = updates.parse_allahabad(json.dumps({"data": [record, *others]}))
    assert [(d.title, d.state) for d in found] == [("WRIC/1/2026", "UP")] and updates.is_official(found[0].url)


def test_paging_stops_when_a_page_repeats():
    pages = {1: "a", 2: "b"}
    opened = []

    def parse(text):
        return [updates.Document(text, "act", text)]

    def fetch_page(url):
        opened.append(url)
        return pages.get(int(url), "b").encode()  # past the end, the site shows the last page again

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(updates, "fetch", fetch_page)
        assert [d.url for d in updates._all_pages(str, parse)] == ["a", "b"]
    assert opened == ["1", "2", "3"]


def test_one_site_being_down_does_not_hide_the_others(monkeypatch):
    def down(since):
        raise OSError("timed out")

    doc = updates.Document(RULING["url"], "ruling", "A v. B", "2026-05-04",
                           "Section 66A of the Information Technology Act is unconstitutional. " * 5)
    monkeypatch.setattr(updates, "SOURCES", {"https://down": down, "https://up": lambda since: [doc]})
    added, failed = updates.find(Queue(), 2026)
    assert failed == ["https://down"] and [(a["effect"], a["state"]) for a in added] == [("changes", "")]


def listed(*urls: str, text: str = "Nothing here. " * 20) -> dict:
    return {"https://list": lambda since: [updates.Document(u, "act", u, text=text) for u in urls]}


def test_stopped_find_keeps_its_work_and_carries_on(data, monkeypatch, capsys):
    monkeypatch.setattr(updates, "SOURCES", listed(*(f"https://prsindia.org/{n}" for n in range(25))))
    find, looked_at = updates.find, []

    def stopped_at_13(queue, since, on_progress):
        def progress(done, total):
            on_progress(done, total)
            if done == 13:
                raise KeyboardInterrupt
        return find(queue, since, progress)

    monkeypatch.setattr(updates, "find", stopped_at_13)
    assert update_agent.main(["find"]) == 130
    assert len(updates.load_queue().documents) == 13 and "10 of 25" in capsys.readouterr().out
    monkeypatch.setattr(updates, "find", find)
    monkeypatch.setattr(updates, "_look_at", lambda doc, readers: looked_at.append(doc.url) or "nothing")
    assert update_agent.main(["find"]) == 0
    assert len(looked_at) == 12 and len(updates.load_queue().documents) == 25


def test_a_killed_find_loses_at_most_the_last_few(data, monkeypatch):
    """A kill gives no chance to save at the end, so the file on disk must already hold the work."""
    monkeypatch.setattr(updates, "SOURCES", listed(*(f"https://prsindia.org/{n}" for n in range(25))))
    on_disk = []
    save = updates.save_queue
    monkeypatch.setattr(updates, "save_queue", lambda q: (save(q), on_disk.append(len(updates.load_queue().documents))))
    update_agent.main(["find"])
    assert on_disk == [10, 20, 25]


def test_sites_run_side_by_side_but_each_gets_four_downloads_at_most(monkeypatch):
    now, most, lock = {"a": 0, "b": 0}, {"a": 0, "b": 0}, threading.Lock()
    both_full = threading.Barrier(8)  # passes only if two sites have four downloads each at the same moment

    def look(doc, readers):
        site = doc.url[8]
        with lock:
            now[site] += 1
            most[site] = max(most[site], now[site])
        both_full.wait(timeout=5)
        with lock:
            now[site] -= 1
        return "nothing"

    monkeypatch.setattr(updates, "_look_at", look)
    monkeypatch.setattr(updates, "SOURCES", listed(*(f"https://{s}.gov.in/{n}" for n in range(8) for s in "ab")))
    added, _ = updates.find(Queue(), 2026)
    assert most == {"a": 4, "b": 4} and len(added) == 16


def test_downloads_are_read_in_other_processes_and_one_failure_is_retried(monkeypatch):
    def fetch(url):
        if url.endswith("bad"):
            raise OSError("reset")
        return ACT_TEXT.encode()

    monkeypatch.setattr(updates, "fetch", fetch)
    monkeypatch.setattr(updates, "SOURCES", listed("https://prsindia.org/ok", "https://prsindia.org/bad", text=""))
    queue = Queue()
    assert [a["effect"] for a in updates.find(queue, 2026)[0]] == ["changes", "unreadable"]
    monkeypatch.setattr(updates, "fetch", lambda url: ACT_TEXT.encode())
    assert [(a["url"][-3:], a["effect"]) for a in updates.find(queue, 2026)[0]] == [("bad", "changes")]


def test_a_file_that_takes_too_long_is_given_up(monkeypatch):
    def stuck(filename, data):
        while True:
            try:
                time.sleep(5)
            except Exception:  # noqa: BLE001 - PDF readers do this; it must not defeat the limit
                pass

    monkeypatch.setattr(timed_read, "document_text", stuck)
    began = time.monotonic()
    with pytest.raises(TimeoutError, match="0.1 seconds"):
        timed_read.read_text("a.pdf", b"", 0.1)
    assert time.monotonic() - began < 2
    monkeypatch.setattr(timed_read, "document_text", lambda filename, data: "fine")
    assert timed_read.read_text("a.pdf", b"", 0.1) == "fine"
    time.sleep(0.2)  # a timer left running would end the program here


def test_a_download_that_drips_forever_is_given_up(monkeypatch):
    import httpx

    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=b"x" * 10))
    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=transport))
    assert updates.fetch("https://prsindia.org/a") == b"x" * 10
    monkeypatch.setattr(updates, "DOWNLOAD_LIMIT_S", -1)
    with pytest.raises(TimeoutError, match="still downloading"):
        updates.fetch("https://prsindia.org/a")


def test_full_judgment_needs_words_that_undo_a_law():
    argued = "The arrest under the Code of Criminal Procedure was in violation of Article 21 of the Constitution. " * 4
    assert updates.classify(argued, "ruling", full_judgment=True) == "mentions"
    undone = argued + "Section 499 of the Indian Penal Code is declared void."
    assert updates.classify(undone, "ruling", full_judgment=True) == "changes"


def test_long_judgment_keeps_its_opening_the_attack_on_the_law_and_its_order():
    filler = "The parties argued at length about the facts. " * 1500
    text = f"OPENING {filler} We hold section 5 to be ultra vires. {filler} ORDER: the petition is allowed."
    kept = updates.excerpts(text, "ruling")
    assert len(kept) <= updates.MAX_PROMPT_CHARS
    assert kept.startswith("OPENING") and "ultra vires" in kept and kept.endswith("ORDER: the petition is allowed.")


# ---------- checks ----------

def test_a_well_proved_draft_has_no_problems():
    assert updates.problems(DraftEvent(**GOOD), ACT, ACT_TEXT, INDEX) == []


@pytest.mark.parametrize("change, expected", [
    (dict(quote="In section 67C the term is now ten years, which nobody wrote"), "not in the document"),
    (dict(section="69A"), "does not name this section"),
    (dict(event_date=None, date_quote=""), "start date is not in the document"),
    (dict(event_date="2026-04-01"), "start date is not proved"),  # the quote says 1 March
    (dict(date_quote="come into force at once in 2026 on day 1 of March"), "start date is not proved"),
    (dict(act="Motor Vehicles Act"), "not an Act LexDiff tracks"),
    (dict(event_type="Struck down"), "cannot come from an Act"),
    (dict(event_type="Improved"), "not an event type"),
    (dict(event_type="Replaced"), "needs its new section"),
    (dict(jurisdiction="ZZ"), "not a state code"),
])
def test_every_unproved_draft_is_blocked(change, expected):
    found = updates.problems(DraftEvent(**{**GOOD, **change}), ACT, ACT_TEXT, INDEX)
    assert any(expected in p for p in found), found


def test_unofficial_source_is_blocked():
    blog = {**ACT, "url": "https://blog.example.com"}
    assert "The source is not an official site." in updates.problems(DraftEvent(**GOOD), blog, ACT_TEXT, INDEX)


# ---------- a person decides ----------

def test_reading_alone_never_changes_the_law_data(data, monkeypatch):
    before = (data / "law_events.csv").read_bytes()
    queue, pid = queued(monkeypatch, ACT, ACT_TEXT, GOOD)
    assert queue.proposals[pid]["status"] == "pending" and (data / "law_events.csv").read_bytes() == before


def test_approval_adds_one_unverified_record(data, monkeypatch):
    before = (data / "law_events.csv").read_text()
    queue, pid = queued(monkeypatch, ACT, ACT_TEXT, GOOD)
    updates.approve(queue, pid, "A. Lawyer", data_dir=data)
    after = (data / "law_events.csv").read_text()
    added = load_csv(data / "law_events.csv").events[-1]
    assert after.startswith(before) and len(after.splitlines()) == len(before.splitlines()) + 1
    assert (added.key, added.verified, added.law_type, added.applies_to) == (("IT Act", "67C"), False, "substantive", "later_offences")
    assert queue.proposals[pid]["decided_by"] == "A. Lawyer"
    with pytest.raises(ValueError, match="already approved"):
        updates.approve(queue, pid, "A. Lawyer", data_dir=data)


def test_blocked_draft_cannot_be_approved_but_a_person_can_supply_the_date(data, monkeypatch):
    queue, pid = queued(monkeypatch, ACT, ACT_TEXT, {**GOOD, "event_date": None, "date_quote": ""})
    with pytest.raises(ValueError, match="start date"):
        updates.approve(queue, pid, "A. Lawyer", data_dir=data)
    assert updates.approve(queue, pid, "A. Lawyer", "2026-06-01", data_dir=data)["event_date"] == "2026-06-01"
    queue, pid = queued(monkeypatch, ACT, ACT_TEXT, {**GOOD, "quote": "made up words that are nowhere in the Act, section 67C"})
    with pytest.raises(ValueError, match="not in the document"):
        updates.approve(queue, pid, "A. Lawyer", "2026-06-01", data_dir=data)


def test_ruling_also_gets_a_judgment_record(data, monkeypatch):
    text = "The Court struck down section 67B of the Information Technology Act, 2000 as violative of Article 19. " * 4
    event = {**GOOD, "section": "67B", "event_type": "Struck down", "event_date": "2026-05-04", "date_quote": "",
             "quote": "struck down section 67B of the Information Technology Act, 2000"}
    queue, pid = queued(monkeypatch, RULING, text, event)
    row = updates.approve(queue, pid, "A. Lawyer", data_dir=data)
    judgment = json.loads((data / "judgments.json").read_text())["judgments"][-1]
    assert (judgment["id"], judgment["decision_date"], judgment["verified"]) == (row["judgment_id"], "2026-05-04", False)
    assert judgment["record_type"] == "section_history" and row["applies_to"] == "from_beginning"


HC_TEXT = "For these reasons section 67B of the Information Technology Act, 2000 is struck down as violative of Article 19. " * 4
HC_EVENT = {**GOOD, "section": "67B", "event_type": "Struck down", "event_date": "2026-05-04", "date_quote": "",
            "quote": "section 67B of the Information Technology Act, 2000 is struck down"}
HC_RULING = {**RULING, "url": "https://delhihighcourt.nic.in/app/showFileJudgment/1.pdf", "title": "A v. UOI, W.P.(C) 7/2026",
             "state": "DL"}


def test_high_court_ruling_is_recorded_as_that_court_and_never_as_the_supreme_court(data, monkeypatch):
    queue, pid = queued(monkeypatch, HC_RULING, HC_TEXT, {**HC_EVENT, "jurisdiction": "DL"})
    row = updates.approve(queue, pid, "A. Lawyer", data_dir=data)
    j = json.loads((data / "judgments.json").read_text())["judgments"][-1]
    assert (j["court"], j["court_level"], j["state"], j["case_number"]) == ("Delhi High Court", "HC", "Delhi", "W.P.(C) 7/2026")
    assert row["judgment_id"] == j["id"] == f"hc_{pid}" and row["jurisdiction"] == "IN"  # its reach comes from the judgment record
    assert "Delhi High Court" in row["source_citation"]


def test_court_event_needs_a_quote_in_which_the_court_does_it():
    cited = {**HC_EVENT, "quote": "Information Technology Act, 2000, section 67B applies to the petitioner"}
    found = updates.problems(DraftEvent(**cited), HC_RULING, cited["quote"], INDEX)
    assert "The quoted evidence does not say the section was struck down." in found


def test_state_act_is_recorded_for_its_state_only(data, monkeypatch):
    act = {**ACT, "state": "BR", "title": "The Bihar IT (Amendment) Act, 2026"}
    queue, pid = queued(monkeypatch, act, ACT_TEXT, GOOD)  # Gemini said all of India
    row = updates.approve(queue, pid, "A. Lawyer", data_dir=data)
    assert row["jurisdiction"] == "BR" and "-br-" in row["event_id"]
    index = load_csv(data / "law_events.csv")
    later = {"offence_date": date(2026, 6, 1), "citations": []}
    bihar, kerala = (assess_citation("IT Act", "67C", ExtractedCase(state=s, **later), index) for s in ("Bihar", "Kerala"))
    assert "Bihar" in bihar.state_note and bihar.status == Status.NEEDS_REVIEW and kerala.state_note is None
    other = updates.problems(DraftEvent(**{**GOOD, "jurisdiction": "KL"}), {**act, "state": "KL"}, ACT_TEXT, index)
    assert other == []  # the same change on the same day in another state is a new record


def test_state_act_cannot_replace_a_section_for_india():
    event = DraftEvent(**{**GOOD, "event_type": "Replaced", "successor_act": "BNS", "successor_section": "1", "change_category": "Changed"})
    assert "A State Act cannot replace a section for all of India." in updates.problems(event, {**ACT, "state": "BR"}, ACT_TEXT, INDEX)


def test_a_downloaded_high_court_judgment_can_be_read_by_hand(data, monkeypatch, tmp_path, capsys):
    gemini_says(monkeypatch, HC_EVENT)
    monkeypatch.setattr(update_agent, "is_configured", lambda: True)
    order = tmp_path / "order.txt"
    order.write_text(HC_TEXT)
    args = ["read", "--file", str(order), "--url", "https://judiciary.karnataka.gov.in/1.pdf", "--title", "A v. B, WP 1/2026",
            "--day", "2026-05-04"]
    assert update_agent.main([*args, "--state", "Atlantis"]) == 2
    assert update_agent.main([*args, "--state", "Karnataka"]) == 0
    doc = updates.load_queue().documents["https://judiciary.karnataka.gov.in/1.pdf"]
    assert updates.issuer(doc) == "Karnataka High Court"


def test_rejected_proposal_does_not_come_back(data, monkeypatch):
    queue, pid = queued(monkeypatch, ACT, ACT_TEXT, GOOD)
    updates.reject(queue, pid, "A. Lawyer", "Not in force yet")
    assert updates.read(queue, ACT, ACT_TEXT, INDEX) == [] and queue.proposals[pid]["status"] == "rejected"


def test_command_line_round_trip(data, monkeypatch, capsys):
    queue, pid = queued(monkeypatch, ACT, ACT_TEXT, {**GOOD, "key_delta": "Term raised.\x1b[2J"})
    updates.save_queue(queue)
    assert update_agent.main(["list"]) == 0
    out = capsys.readouterr().out
    assert pid in out and "\x1b" not in out  # a web page cannot send control codes to the terminal
    assert update_agent.main(["approve", "nope", "--by", "A"]) == 1
    assert update_agent.main(["reject", pid, "--by", "A", "--why", "Duplicate"]) == 0
    assert updates.load_queue().proposals[pid]["why"] == "Duplicate"
