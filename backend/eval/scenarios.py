"""Synthetic test documents: each scenario is written out in two of three drafting styles, with the right answer fixed by hand.

A fourth style, "petition", was written after the fallback reader was last changed and is scored separately (`held_out`).
If you tune the reader on it, it stops being a fair test: write a new one.

`expect` states the LAW, not LexDiff's current output. "=" means the cited section still governs; "BNS 303(2)" means that section
replaces it; "gone" means no equivalent; "review" means a lawyer must decide (facts missing, courts divided, struck down, ...).
All facts are invented. Nothing here comes from a real case file.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

LONG = {"IPC": "Indian Penal Code, 1860", "CrPC": "Code of Criminal Procedure, 1973", "IEA": "Indian Evidence Act, 1872",
        "BNS": "Bharatiya Nyaya Sanhita, 2023", "BNSS": "Bharatiya Nagarik Suraksha Sanhita, 2023",
        "BSA": "Bharatiya Sakshya Adhiniyam, 2023", "IT Act": "Information Technology Act, 2000"}
SHORT = {**{k: k for k in LONG}, "CrPC": "Cr.P.C.", "IT Act": "IT Act"}


@dataclass(frozen=True)
class Scenario:
    id: str
    state: str
    offence: str          # "", "2024-08-18", or "2024-05-03/2024-08-20"
    fir: str
    filed: str
    expect: dict[str, str]


def _s(id_: str, state: str, offence: str, fir: str, filed: str, expect: str) -> Scenario:
    pairs = (p.split("->") for p in expect.split(";"))
    return Scenario(id_, state, offence, fir, filed, {k.strip(): v.strip() for k, v in pairs})


MH, UP = "Maharashtra", "Uttar Pradesh"
SCENARIOS = [
    # ordinary cases, wholly after the change
    _s("theft-after", MH, "2024-08-18", "2024-08-20", "2024-10-10", "IPC 379->BNS 303(2); CrPC 439->BNSS 483"),
    _s("murder-after", "Rajasthan", "2024-09-02", "2024-09-02", "2025-01-15", "IPC 302->BNS 103(1); IPC 34->BNS 3(5); CrPC 173->BNSS 193"),
    _s("assault-after", "Karnataka", "2024-11-05", "2024-11-06", "2024-12-01", "IPC 323->BNS 115(2); IPC 504->BNS 352; CrPC 482->BNSS 528"),
    _s("modesty-after", "Delhi", "2025-02-10", "2025-02-11", "2025-03-05", "IPC 354->BNS 74; IPC 354D->BNS 78; CrPC 438->BNSS 482"),
    _s("dowry-after", "Bihar", "2024-10-01", "2024-10-03", "2025-02-20", "IPC 304B->BNS 80; IPC 498A->BNS 85; IEA 113B->BSA 118"),
    _s("negligence-after", "Gujarat", "2024-12-24", "2024-12-24", "2025-01-30", "IPC 304A->BNS 106(1); IPC 279->BNS 281; CrPC 436->BNSS 478"),
    _s("extortion-after", "Punjab", "2025-01-09", "2025-01-12", "2025-02-18", "IPC 384->BNS 308(2); IPC 387->BNS 308(4); CrPC 439->BNSS 483"),
    _s("forgery-after", "Tamil Nadu", "2024-07-15", "2024-09-01", "2024-11-11", "IPC 467->BNS 338; IPC 471->BNS 340(2); CrPC 239->BNSS 262"),
    _s("defamation-after", MH, "2024-08-05", "", "2024-10-21", "IPC 500->BNS 356(2); CrPC 200->BNSS 223"),
    _s("riot-after", "Haryana", "2024-07-31", "2024-08-01", "2024-08-29", "IPC 147->BNS 191(2); IPC 149->BNS 190; CrPC 437->BNSS 480"),
    _s("trespass-after", "Kerala", "2025-03-14", "2025-03-15", "2025-04-02", "IPC 448->BNS 329(4); IPC 427->BNS 324(4); CrPC 482->BNSS 528"),
    _s("evidence-after", MH, "2024-08-18", "2024-08-20", "2025-06-10", "IEA 65B->BSA 63; CrPC 311->BNSS 348"),
    # wholly before the change
    _s("cheating-before", MH, "2022-04-11", "2022-05-02", "2024-03-18", "IPC 420->=; IPC 406->=; CrPC 438->="),
    _s("murder-before", "Assam", "2019-01-20", "2019-01-21", "2023-07-07", "IPC 302->=; IPC 201->=; CrPC 439->="),
    _s("dacoity-before", "Bihar", "2021-06-06", "2021-06-06", "2022-02-14", "IPC 395->=; IPC 412->=; CrPC 439->="),
    _s("trial-evidence-before", "Rajasthan", "2020-02-02", "2020-02-03", "2024-01-22", "IEA 65B->=; CrPC 313->="),
    # older offence, FIR after the change: IPC stays, procedure moves
    _s("old-offence-new-fir", MH, "2023-10-10", "2024-08-20", "2024-09-05", "IPC 420->=; IPC 120B->=; CrPC 439->BNSS 483; CrPC 41A->BNSS 35(3)"),
    _s("cruelty-old-offence", "Delhi", "2021-03-03", "2024-07-19", "2024-08-30", "IPC 498A->=; IPC 406->=; CrPC 482->BNSS 528"),
    _s("eve-of-change", "Karnataka", "2024-06-30", "2024-07-02", "2024-07-25", "IPC 323->=; IPC 341->=; CrPC 438->BNSS 482"),
    _s("rape-old-offence", "Rajasthan", "2023-05-05", "2024-07-08", "2024-08-01", "IPC 376(2)(n)->=; IPC 506->=; CrPC 439->BNSS 483"),
    _s("first-day", "Gujarat", "2024-07-01", "2024-07-01", "2024-07-20", "IPC 324->BNS 118(1); CrPC 154->BNSS 173"),
    # courts divided: FIR before, application after
    _s("pending-fir-bail", "Delhi", "2023-11-02", "2023-11-14", "2024-08-14", "IPC 420->=; CrPC 438->review"),
    _s("pending-fir-quash", "Rajasthan", "2022-08-08", "2022-09-01", "2024-09-12", "IPC 498A->=; CrPC 482->review"),
    # facts that a tool must not guess
    _s("straddling-offence", MH, "2024-05-03/2024-08-20", "2024-08-25", "2024-10-10", "IPC 420->review; CrPC 439->BNSS 483"),
    _s("no-offence-date", "Punjab", "", "2024-08-20", "2024-10-10", "IPC 406->review; CrPC 439->BNSS 483"),
    _s("no-filing-date", "Kerala", "2024-08-18", "2024-08-20", "", "IPC 379->BNS 303(2); CrPC 482->review"),
    # new codes cited
    _s("new-code-right", MH, "2024-08-18", "2024-08-20", "2024-10-10", "BNS 303(2)->=; BNSS 483->=; BNS 318(4)->="),
    _s("new-code-too-early", MH, "2023-10-10", "2023-11-14", "2024-10-10", "BNS 318(4)->review"),
    _s("invented-section", "Delhi", "2024-08-18", "2024-08-20", "2024-10-10", "BNS 999->review; BNS 303(2)->="),
    _s("not-in-force", "Tamil Nadu", "2025-01-02", "2025-01-02", "2025-01-20", "BNS 106(2)->review; BNS 281->="),
    # precedent and state law
    _s("struck-down", "Kerala", "2014-03-01", "2014-03-09", "2016-01-11", "IT Act 66A->review; IPC 509->="),
    _s("read-down", "Delhi", "2017-03-01", "2017-03-05", "2019-02-02", "IPC 377->review"),
    _s("377-after-repeal", MH, "2024-08-18", "2024-08-20", "2024-10-10", "IPC 377->gone; IPC 506->BNS 351(2)"),
    _s("struck-down-1983", "Punjab", "1980-02-01", "1980-02-02", "1984-01-10", "IPC 303->review; IPC 302->="),
    _s("sedition-on-hold", "Karnataka", "2020-02-10", "2020-02-11", "2023-03-01", "IPC 124A->review; IPC 505(2)->="),
    _s("dropped-sections", "Delhi", "2024-08-18", "2024-08-20", "2024-10-10", "IPC 124A->gone; IPC 309->gone; IPC 497->gone"),
    _s("mh-anticipatory-bail", MH, "2024-08-18", "2024-08-20", "2024-10-10", "CrPC 438->BNSS 482; IPC 303->BNS 104"),
    _s("up-anticipatory-bail", UP, "2024-08-18", "2024-08-20", "2024-10-10", "CrPC 438->review; IPC 379->BNS 303(2)"),
    _s("up-regular-bail", UP, "2024-08-18", "2024-08-20", "2024-10-10", "CrPC 439->BNSS 483; IPC 411->BNS 317(2)"),
]


def _ordinal(day: int) -> str:
    return f"{day}{'th' if 11 <= day <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th')}"


def _day(iso: str, style: str) -> str:
    d = date.fromisoformat(iso)
    if style == "petition":
        return f"{d:%d/%m/%Y}"
    if style == "short":
        return f"{d:%d.%m.%Y}"
    if style == "narrative":
        return f"{_ordinal(d.day)} {d:%B}, {d.year}"
    return f"{d.day} {d:%B %Y}"


def _cites(expect: dict[str, str], style: str) -> list[str]:
    """Citations grouped by Act, in the words that style would use."""
    groups: dict[str, list[str]] = {}
    for key in expect:
        act, sec = key.rsplit(" ", 1)
        groups.setdefault(act, []).append(sec)
    out = []
    for act, secs in groups.items():
        if style == "short":
            out.append(f"u/s {', '.join(secs)} {SHORT[act]}")
        else:
            listed = secs[0] if len(secs) == 1 else ", ".join(secs[:-1]) + " and " + secs[-1]
            out.append(f"Section{'s' if len(secs) > 1 else ''} {listed} of the {LONG[act]}")
    return out


def render(s: Scenario, style: str) -> str:
    """The scenario as a document in one drafting style: formal | short | narrative."""
    first, _, last = s.offence.partition("/")
    day = {k: _day(v, style) if v else "" for k, v in (("first", first), ("last", last), ("fir", s.fir), ("filed", s.filed))}
    cites = _cites(s.expect, style)
    if style == "short":
        lines = [f"BEFORE THE LD. COURT, {s.state.upper()}", f"State: {s.state}. Application by the accused."]
        lines += [f"The matter concerns {c}." for c in cites]
        if first:
            lines.append(f"Incident dated {day['first']}{' to ' + day['last'] if last else ''}.")
        if s.fir:
            lines.append(f"FIR No. 212 dated {day['fir']}.")
        if s.filed:
            lines.append(f"Date: {day['filed']}")
    elif style == "narrative":
        lines = [f"IN THE HIGH COURT FOR THE STATE OF {s.state.upper()}", f"The applicant lives in {s.state} and has no criminal record."]
        if first:
            when = f"between {day['first']} and {day['last']}" if last else f"on {day['first']}"
            lines.append(f"The offence is said to have been committed {when}.")
        if s.fir:
            lines.append(f"The police registered the FIR on {day['fir']}.")
        lines += [f"Reliance is placed on {c}." for c in cites]
        if s.filed:
            lines.append(f"This application was filed on {day['filed']}.")
    else:
        lines = [f"IN THE COURT OF SESSION, {s.state}", "MOST RESPECTFULLY SHOWETH:"]
        lines += [f"{i}. That the applicant is concerned with {c}." for i, c in enumerate(cites, 1)]
        if first:
            when = f"from {day['first']} to {day['last']}" if last else f"on {day['first']}"
            lines.append(f"That the alleged offence took place {when}.")
        if s.fir:
            lines.append(f"That the FIR was registered on {day['fir']}.")
        if s.filed:
            lines.append(f"Filed on {day['filed']}.")
    return "\n".join(lines)


def render_petition(s: Scenario) -> str:
    """The held-out style: closer to how petitions are really worded."""
    first, _, last = s.offence.partition("/")
    groups: dict[str, list[str]] = {}
    for key in s.expect:
        act, sec = key.rsplit(" ", 1)
        groups.setdefault(act, []).append(sec)
    year = (s.fir or s.filed or "2024")[:4]
    lines = [f"IN THE HIGH COURT OF JUDICATURE, {s.state.upper()}", f"CRIMINAL APPLICATION NO. 1187 OF {(s.filed or '2025')[:4]}",
             "Mr. A. B. Sample, aged 41 years, Occupation: Business ... Applicant", "Versus", f"State of {s.state} ... Respondent"]
    if s.fir:
        lines.append(f"1. The Applicant is arrayed as an accused in C.R. No. 0212/{year}, FIR dated {_day(s.fir, 'petition')}.")
    for act, secs in groups.items():
        if act in ("IPC", "BNS", "IT Act"):
            lines.append(f"2. It is alleged that offences punishable under Sections {' r/w '.join(secs)} of the {LONG[act].split(',')[0]} are made out.")
        else:
            lines.append(f"3. The Applicant invokes section {' and section '.join(secs)} of {LONG[act].split(',')[0]}.")
    if first:
        span = f"between {_day(first, 'petition')} and {_day(last, 'petition')}" if last else f"on {_day(first, 'petition')}"
        lines.append(f"4. As per the prosecution, the occurrence took place {span}.")
    lines += ["5. The Applicant was born on 04/02/1983 and has roots in society.", "PRAYER: the application may kindly be allowed."]
    if s.filed:
        d = date.fromisoformat(s.filed)
        lines.append(f"Dated this {_ordinal(d.day)} day of {d:%B}, {d.year}")
    return "\n".join(lines)


def held_out() -> list[tuple[Scenario, str, str]]:
    return [(s, "petition", render_petition(s)) for s in SCENARIOS]


def documents() -> list[tuple[Scenario, str, str]]:
    """(scenario, style, text): every scenario in two of the three styles."""
    styles = ("formal", "short", "narrative")
    return [(s, st, render(s, st)) for i, s in enumerate(SCENARIOS) for st in (styles[i % 3], styles[(i + 1) % 3])]
