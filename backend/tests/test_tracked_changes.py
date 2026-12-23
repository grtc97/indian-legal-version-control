"""Tracked changes in the original Word file: accept all = the new wording, reject all = exactly the original."""
import copy
import io
import json

import docx
import pytest
from docx.oxml.ns import qn
from fastapi.testclient import TestClient

from app.main import app
from app.models import Redline
from app.tracked_changes import apply_tracked_changes

client = TestClient(app)
pytestmark = pytest.mark.usefixtures("signed_in")
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
START = "The allegation under Section 379 of the Indian Penal Code, 1860"
SENTENCE = START + " is false, and Section 506 of the Indian Penal Code, 1860 is not made out."


def redline(act, section, old, new, verified=True) -> Redline:
    return Redline(act=act, section=section, original_text=old, suggested_text=new, explanation="", verified=verified)


THEFT = redline("IPC", "379", SENTENCE,
                SENTENCE.replace("Section 379 of the Indian Penal Code, 1860", "Section 303(2) of the Bharatiya Nyaya Sanhita, 2023"))
THREAT = redline("IPC", "506", SENTENCE,
                 SENTENCE.replace("Section 506 of the Indian Penal Code, 1860", "Section 351(2) of the Bharatiya Nyaya Sanhita, 2023"))


def build(*paragraphs) -> bytes:
    """A .docx; a paragraph is a string, or a list of (text, bold) runs."""
    d = docx.Document()
    for p in paragraphs:
        para = d.add_paragraph()
        for text, bold in [(p, False)] if isinstance(p, str) else p:
            para.add_run(text).bold = bold
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def settle(data: bytes, accept: bool) -> list[str]:
    """Paragraph texts after 'Accept all' or 'Reject all' in Word."""
    body = copy.deepcopy(docx.Document(io.BytesIO(data)).element.body)
    dropped = "w:del" if accept else "w:ins"
    for mark in list(body.iter(qn(dropped))):
        mark.getparent().remove(mark)
    return ["".join("\t" if n.tag == qn("w:tab") else "\n" if n.tag == qn("w:br") else n.text or ""
                    for n in p.iter(qn("w:t"), qn("w:delText"), qn("w:tab"), qn("w:br")) if n.getparent().tag == qn("w:r"))
            for p in body.iter(qn("w:p"))]


def test_two_changes_to_one_sentence_are_merged():
    data = build("Heading", SENTENCE)
    done = apply_tracked_changes(data, [THEFT, THREAT])
    assert (len(done.placed), done.unplaced, done.remaining) == (2, [], 0)
    assert settle(done.content, accept=True)[1] == (
        "The allegation under Section 303(2) of the Bharatiya Nyaya Sanhita, 2023 is false, and Section 351(2) of the "
        "Bharatiya Nyaya Sanhita, 2023 is not made out.")
    assert settle(done.content, accept=False) == ["Heading", SENTENCE]


def test_edits_are_small_and_keep_the_formatting():
    runs = [("The allegation under Sec", False), ("tion 37", True), ("9 of the Indian Penal Code, 1860", False),
            (SENTENCE[len(START):], False)]
    done = apply_tracked_changes(build(runs), [THEFT])
    body = docx.Document(io.BytesIO(done.content)).element.body
    deleted = ["".join(t.text for t in d.iter(qn("w:delText"))) for d in body.iter(qn("w:del"))]
    assert "".join(deleted).startswith("379") and "allegation" not in "".join(deleted)
    first = next(body.iter(qn("w:ins")))
    assert first.find(".//" + qn("w:b")) is not None  # typed over bold text, so bold
    assert settle(done.content, accept=False)[0] == SENTENCE


def test_quotes_spaces_and_tables_do_not_stop_a_match():
    d = docx.Document()
    d.add_table(rows=1, cols=1).cell(0, 0).text = "The State\u2019s  case under Section 420 of the IPC\tfails."
    out = io.BytesIO()
    d.save(out)
    r = redline("IPC", "420", "The State's case under Section 420 of the IPC fails.",
                "The State's case under Section 318(4) of the BNS fails.")
    done = apply_tracked_changes(out.getvalue(), [r])
    assert "The State\u2019s  case under Section 318(4) of the BNS\tfails." in settle(done.content, accept=True)


def test_what_cannot_be_placed_is_reported_and_the_rest_still_goes_in():
    ghost = redline("IPC", "420", "A sentence that is not in the file, Section 420 of the IPC.", "Section 318(4) of the BNS.")
    clash = redline("IPC", "379", SENTENCE, SENTENCE.replace("Section 379", "Section 305"))
    done = apply_tracked_changes(build(SENTENCE), [THEFT, ghost, clash])
    assert [r.section for r in done.placed] == ["379"] and done.unplaced == [ghost, clash]


def test_old_mentions_left_elsewhere_are_counted():
    done = apply_tracked_changes(build("PETITION UNDER SECTION 379 OF THE INDIAN PENAL CODE, 1860", SENTENCE), [THEFT])
    assert done.remaining == 1


def test_unverified_change_is_marked_in_the_author_name():
    done = apply_tracked_changes(build(SENTENCE), [THEFT.model_copy(update={"verified": False})])
    authors = {m.get(qn("w:author")) for m in docx.Document(io.BytesIO(done.content)).element.body.iter(qn("w:ins"), qn("w:del"))}
    assert authors == {"LexDiff (not verified)"}


def test_another_persons_tracked_change_is_left_alone():
    once = apply_tracked_changes(build(SENTENCE), [THEFT]).content
    on_top = redline("IPC", "379", settle(once, accept=True)[0], settle(once, accept=True)[0].replace("303(2)", "305"))
    assert apply_tracked_changes(once, [on_top]).unplaced == [on_top]


@pytest.mark.parametrize("sample", ["case1", "case1b", "case2", "writ1", "writ2"])
def test_samples_round_trip(sample):
    result = client.post(f"/api/analyze/sample/{sample}").json()
    r = client.post("/api/export/tracked", data={"sample_id": sample, "accepted": json.dumps(result["redlines"])})
    if not result["redlines"]:
        assert r.status_code == 422
        return
    from app.main import SAMPLES, SAMPLES_DIR
    original = (SAMPLES_DIR / SAMPLES[sample][0]).with_suffix(".docx").read_bytes()
    if r.status_code == 422:
        assert "redline report" in r.json()["detail"]
        return
    summary = json.loads(r.headers["X-LexDiff-Tracked"])
    assert summary["placed"] + len(summary["unplaced"]) == summary["total"]
    assert settle(r.content, accept=False) == settle(original, accept=False)


def test_upload_must_be_a_word_file_and_needs_an_accepted_change():
    body = {"accepted": json.dumps([THEFT.model_dump()])}
    assert client.post("/api/export/tracked", data=body, files={"file": ("a.pdf", b"%PDF", "application/pdf")}).status_code == 415
    assert client.post("/api/export/tracked", data=body, files={"file": ("a.docx", b"junk", DOCX)}).status_code == 422
    assert client.post("/api/export/tracked", data={"accepted": "[]", "sample_id": "case2"}).status_code == 422
    good = client.post("/api/export/tracked", data=body, files={"file": ("My Petition.docx", build(SENTENCE), DOCX)})
    assert good.status_code == 200 and good.headers["X-LexDiff-Filename"].startswith("LexDiff_Tracked-Changes_My-Petition_")
