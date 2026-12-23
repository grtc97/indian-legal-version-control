"""Regression: offence ranges and repeated incidents were cut to their first date, so an offence running
across 1 July 2024 was confidently called old law. Covers the no-Gemini extractor and the whole pipeline."""
from datetime import date

import pytest

from app.extract import extract_with_regex
from app.models import Status
from app.pipeline import analyze


@pytest.mark.parametrize("sentence, start, end", [
    ("The alleged offence took place between 3 May 2024 and 20 August 2024.", date(2024, 5, 3), date(2024, 8, 20)),
    ("The alleged offence took place from 28 June to 5 July 2024.", date(2024, 6, 28), date(2024, 7, 5)),
    ("The offences were committed on 3 May 2024, 9 June 2024 and 20 August 2024.", date(2024, 5, 3), date(2024, 8, 20)),
    ("The first incident occurred on 3 May 2024. A second incident occurred on 20 August 2024.",
     date(2024, 5, 3), date(2024, 8, 20)),
    ("The incident occurred on 18 August 2024. The offence was reported and the FIR registered on 20 August 2024.",
     date(2024, 8, 18), None),
    ("The offence has continued from 3 May 2024 till date. Date: 10 October 2024", date(2024, 5, 3), date(2024, 10, 10)),
    ("The offence has continued from 3 May 2024 till date.", None, None),  # end unknown: never guess
    ("The offence took place on 31 June 2024.", None, None),               # impossible date: no crash
    # The date first: this was missed, so the first of two incidents was silently ignored.
    ("On 3 May 2024 the accused committed an offence and on 20 August 2024 another.", date(2024, 5, 3), date(2024, 8, 20)),
    ("On 3 May 2024, the incident at the shop took place.", date(2024, 5, 3), None),
    ("On 14 November 2023 the police registered an FIR for the offences that were committed.", None, None),
    ("On 14 November 2023 the accused was arrested; the offence was committed earlier.", None, None),
    ("On 5 July 2024 the court took cognizance of the offence that was committed.", None, None),
])
def test_offence_dates_from_text(sentence, start, end):
    found = extract_with_regex(sentence)
    assert (found.offence_date, found.offence_end_date) == (start, end)


@pytest.mark.parametrize("text, offence, end, fir, filed", [
    ("Date of offence: 10 October 2023.", date(2023, 10, 10), None, None, None),
    ("DATE OF OFFENCE : 10.10.2023, FIR dated 14.11.2023", date(2023, 10, 10), None, date(2023, 11, 14), None),
    ("Date of offence: 10 October 2023\nPlace: Pune\nComplaint dated 14 November 2023", date(2023, 10, 10), None, None, None),
    ("Date and time of the alleged incident - 3rd May, 2024 at 8 pm", date(2024, 5, 3), None, None, None),
    ("Dates of offence: 28 June to 5 July 2024", date(2024, 6, 28), date(2024, 7, 5), None, None),
    ("Offence Date: 10 October 2023\nFIR Date: 14 November 2023\nPlace: Pune Date: 14 August 2024",
     date(2023, 10, 10), None, date(2023, 11, 14), date(2024, 8, 14)),
    ("Date of FIR: 14 November 2023. Date of filing: 14 August 2024.", None, None, date(2023, 11, 14), date(2024, 8, 14)),
    ("Offence Date: 10 October 2023", date(2023, 10, 10), None, None, None),       # was read as the filing date
    ("Date of registration of offence: 14 November 2023", None, None, None, None),  # not when the offence happened
])
def test_dates_written_as_form_labels(text, offence, end, fir, filed):
    found = extract_with_regex(text)
    assert (found.offence_date, found.offence_end_date, found.fir_date, found.filing_date) == (offence, end, fir, filed)


def test_straddling_offence_gets_no_automatic_change():
    text = ("Application under Section 482 of the BNSS. The alleged offence under Section 420 of the IPC took place between "
            "3 May 2024 and 20 August 2024. The FIR was registered on 25 August 2024. Filed on 10 October 2024.")
    result = analyze("straddle.txt", text.encode(), use_cache=False)
    ipc = next(a for a in result.assessments if a.act == "IPC")
    assert ipc.status == Status.NEEDS_REVIEW
    assert not [r for r in result.redlines if r.act == "IPC"]
