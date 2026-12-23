"""Accuracy on the wider test set: synthetic documents with hand-fixed answers, and published High Court rulings.

Usage (from backend/):
    python -m eval.run_cases                  # no Gemini: regex extraction + the rules engine (free)
    python -m eval.run_cases --mode live      # Gemini reads every document (paid: one call per document)

Each citation is scored one of three ways. The number that matters most is `wrong`:
    exact     LexDiff gives the right answer
    cautious  LexDiff says Needs review although the law gives an answer (safe, but costs the lawyer time)
    wrong     LexDiff gives a firm answer that is not the law, or misses the citation
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.applicability import assess_case, assess_citation  # noqa: E402
from app.data_store import get_index, normalize_act, normalize_section  # noqa: E402
from app.extract import extract, extract_with_regex  # noqa: E402
from app.models import Assessment, ExtractedCase, Status  # noqa: E402
from eval.scenarios import documents, held_out  # noqa: E402

log = logging.getLogger("lexdiff.eval")
RULINGS = Path(__file__).with_name("rulings.json")
RESULTS = Path(__file__).with_name("results")
LIVE_WORKERS = 4


def grade(a: Assessment | None, cited: str, truth: str) -> str:
    """exact | cautious | wrong. `truth`: '=' keeps the cited section, 'gone', 'review', or the replacing section."""
    if a is None:
        return "wrong"
    if a.status == Status.NEEDS_REVIEW:
        return "exact" if truth == "review" else "cautious"
    if truth in ("=", cited):
        return "exact" if a.status in (Status.VALID, Status.OLD_LAW_APPLIES) else "wrong"
    if truth == "gone":
        return "exact" if a.status == Status.REPEALED else "wrong"
    moved = a.status in (Status.RENUMBERED, Status.CHANGED) and f"{a.new_act} {a.new_section}" == truth
    return "exact" if moved else "wrong"


def _find(assessments: list[Assessment], cited: str) -> Assessment | None:
    act, sec = cited.rsplit(" ", 1)
    key = (normalize_act(act), normalize_section(sec))
    return next((a for a in assessments if (normalize_act(a.act), normalize_section(a.section)) == key), None)


def score_document(doc: tuple, live: bool) -> dict:
    s, style, text = doc
    case = extract(f"{s.id}.txt", text.encode(), []) if live else extract_with_regex(text)
    first, _, last = s.offence.partition("/")
    facts = {"offence_date": first, "offence_end_date": last, "fir_date": s.fir, "filing_date": s.filed, "state": s.state}
    wrong_facts = [f"{k}: wanted {v or 'none'}, got {getattr(case, k) or 'none'}" for k, v in facts.items()
                   if str(getattr(case, k) or "") != v]
    found = assess_case(case, get_index())
    grades = {cited: grade(_find(found, cited), cited, truth) for cited, truth in s.expect.items()}
    return {"id": s.id, "style": style, "grades": grades, "wrong_facts": wrong_facts, "facts": len(facts)}


def score_ruling(r: dict) -> dict:
    dates = {k: date.fromisoformat(r[k]) for k in ("offence_date", "fir_date", "filing_date") if r.get(k)}
    case = ExtractedCase(state=r["state"], **dates)
    grades = {}
    for h in r["held"]:
        cited = f"{h['act']} {h['section']}"
        grades[cited] = grade(assess_citation(h["act"], h["section"], case, get_index()), cited, h["applies"])
    return {"id": r["id"], "case": r["case"], "court": r["court"], "grades": grades}


def summarise(scored: list[dict]) -> dict:
    counts = Counter(g for d in scored for g in d["grades"].values())
    return {"items": len(scored), "citations": sum(counts.values()), **{k: counts[k] for k in ("exact", "cautious", "wrong")}}


def run(live: bool = False) -> dict:
    docs = documents() + held_out()
    with ThreadPoolExecutor(max_workers=LIVE_WORKERS if live else 1) as pool:
        scored = list(pool.map(lambda d: score_document(d, live), docs))
    groups = {"documents": [d for d in scored if d["style"] != "petition"], "held_out": [d for d in scored if d["style"] == "petition"]}
    rulings = [score_ruling(r) for r in json.loads(RULINGS.read_text(encoding="utf-8"))["rulings"]]
    summaries = {}
    for name, group in groups.items():
        total = sum(d["facts"] for d in group)
        summaries[name] = {**summarise(group), "facts_correct": total - sum(len(d["wrong_facts"]) for d in group), "facts": total}
    return {"mode": "live" if live else "fallback", "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
            **summaries, "rulings": summarise(rulings),
            "problems": [d for d in scored if d["wrong_facts"] or set(d["grades"].values()) - {"exact"}], "ruling_results": rulings}


def main() -> int:
    parser = argparse.ArgumentParser(description="Score LexDiff on the wider test set")
    parser.add_argument("--mode", choices=("fallback", "live"), default="fallback")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("app").setLevel(logging.ERROR)
    report = run(args.mode == "live")
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"cases_{report['mode']}.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    log.info("Documents: %s\nHeld out:  %s\nRulings:   %s", report["documents"], report["held_out"], report["rulings"])
    for p in report["problems"]:
        log.info("  %s (%s): %s %s", p["id"], p["style"], {k: v for k, v in p["grades"].items() if v != "exact"}, p["wrong_facts"])
    log.info("Saved %s", path)
    return 1 if any(report[k]["wrong"] for k in ("documents", "held_out", "rulings")) else 0


if __name__ == "__main__":
    sys.exit(main())
