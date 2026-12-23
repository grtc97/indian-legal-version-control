"""Evaluate LexDiff on the sample documents: accuracy, verification and latency.

Runs the full pipeline (extract -> engine -> redlines -> verifier) on every sample
(PDF and DOCX), compares the output with eval/expected.json and prints a table.

Usage (from backend/):
    python -m eval.run_eval --mode fallback     # no Gemini: regex extraction + template redlines (free)
    python -m eval.run_eval --mode live         # real Gemini calls (costs a little; needs GEMINI_API_KEY)
    python -m eval.run_eval --mode live --samples case1 case1b --formats pdf

Results are also written to eval/results/<mode>.json. Caching is disabled, so every run is fresh.
"""
from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app import gemini_client  # noqa: E402
from app.config import SAMPLES_DIR, settings  # noqa: E402
from app.data_store import normalize_act, normalize_section  # noqa: E402
from app.models import AnalysisResult  # noqa: E402
from app.pipeline import analyze  # noqa: E402

log = logging.getLogger("lexdiff.eval")
EXPECTED_FILE = Path(__file__).with_name("expected.json")
RESULTS_DIR = Path(__file__).with_name("results")
FACT_FIELDS = ("offence_date", "offence_end_date", "fir_date", "filing_date", "state")


@dataclass
class DocScore:
    """Scores for one document in one format."""
    sample: str
    file: str
    facts_correct: int = 0
    facts_scored: int = 0
    citations_expected: int = 0
    citations_found: int = 0
    citations_extra: int = 0
    status_correct: int = 0
    mapping_correct: int = 0
    mapping_scored: int = 0
    redlines: int = 0
    redlines_verified: int = 0
    tool_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    fallback_steps: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _key(act: str, section: str) -> tuple[str, str]:
    return normalize_act(act), normalize_section(section)


def _match(gold: dict, assessments: list) -> object | None:
    """The assessment for a gold citation (section '*' matches the instrument alone)."""
    g_act, g_sec = _key(gold["act"], gold["section"]) if gold["section"] != "*" else (normalize_act(gold["act"]), "*")
    for a in assessments:
        a_act, a_sec = _key(a.act, a.section)
        if a_act == g_act and (g_sec == "*" or a_sec == g_sec):
            return a
    return None


def score_facts(score: DocScore, expected: dict, result: AnalysisResult) -> None:
    for name in FACT_FIELDS:
        want = expected["facts"].get(name, "any")
        if want == "any":
            continue
        got = getattr(result.case, name)
        got = got.isoformat() if hasattr(got, "isoformat") else got
        ok = (got is None) if want is None else (got is not None and str(want).lower() in str(got).lower())
        score.facts_scored += 1
        score.facts_correct += ok
        if not ok:
            score.errors.append(f"{name}: expected {want}, got {got}")


def score_citations(score: DocScore, expected: dict, result: AnalysisResult) -> None:
    matched_ids: set[int] = set()
    for gold in expected["citations"]:
        score.citations_expected += 1
        a = _match(gold, result.assessments)
        label = f"{gold['act']} {gold['section']}"
        if a is None:
            score.errors.append(f"missed citation {label}")
            continue
        matched_ids.add(id(a))
        score.citations_found += 1
        if a.status.value == gold["status"]:
            score.status_correct += 1
        else:
            score.errors.append(f"{label}: expected {gold['status']}, got {a.status.value}")
        if "new_section" in gold:
            score.mapping_scored += 1
            if normalize_section(a.new_section or "") == normalize_section(gold["new_section"]):
                score.mapping_correct += 1
            else:
                score.errors.append(f"{label}: expected -> {gold['new_section']}, got {a.new_section}")
    extras = [f"{a.act} {a.section}" for a in result.assessments if id(a) not in matched_ids]
    score.citations_extra = len(extras)
    if extras:
        score.errors.append("extra citations: " + ", ".join(extras))


def score_document(sample: str, expected: dict, path: Path) -> DocScore:
    score = DocScore(sample=sample, file=path.name)
    try:
        result = analyze(path.name, path.read_bytes(), use_cache=False)
    except Exception as err:  # noqa: BLE001 - one broken document must not stop the evaluation
        log.exception("Pipeline failed on %s", path.name)
        score.errors.append(f"pipeline error: {err}")
        return score
    score_facts(score, expected, result)
    score_citations(score, expected, result)
    score.redlines = len(result.redlines)
    score.redlines_verified = sum(r.verified for r in result.redlines)
    score.latency_ms = result.total_latency_ms
    for step in result.audit_trace:
        score.tool_calls += len(step.tool_calls)
        score.tokens_in += step.tokens_in or 0
        score.tokens_out += step.tokens_out or 0
        if step.status == "fallback" and step.step != "Law data":
            score.fallback_steps.append(f"{step.step}: {step.detail}")
    return score


def _pct(num: int, den: int) -> str:
    return f"{100 * num / den:5.1f}%" if den else "   n/a"


def summarise(scores: list[DocScore]) -> dict:
    def total(attr: str) -> int:
        return sum(getattr(s, attr) for s in scores)

    latencies = [s.latency_ms for s in scores if not any(e.startswith("pipeline error") for e in s.errors)]
    return {
        "documents": len(scores),
        "fact_accuracy": total("facts_correct") / max(total("facts_scored"), 1),
        "citation_recall": total("citations_found") / max(total("citations_expected"), 1),
        "extra_citations": total("citations_extra"),
        "status_accuracy": total("status_correct") / max(total("citations_expected"), 1),
        "mapping_accuracy": total("mapping_correct") / max(total("mapping_scored"), 1),
        "redlines": total("redlines"),
        "redlines_verified": total("redlines_verified"),
        "tool_calls": total("tool_calls"),
        "tokens_in": total("tokens_in"),
        "tokens_out": total("tokens_out"),
        "latency_ms_median": int(statistics.median(latencies)) if latencies else None,
        "latency_ms_max": max(latencies) if latencies else None,
        "documents_with_fallback": sum(bool(s.fallback_steps) for s in scores),
    }


def print_report(scores: list[DocScore], summary: dict, mode: str) -> None:
    print(f"\nLexDiff evaluation · mode={mode} · extract={settings.model_extract} · reason={settings.model_reason}\n")
    head = f"{'file':44} {'facts':>6} {'recall':>7} {'status':>7} {'mapping':>8} {'redl.':>6} {'tools':>5} {'ms':>7}"
    print(head)
    print("-" * len(head))
    for s in scores:
        print(f"{s.file:44} {_pct(s.facts_correct, s.facts_scored):>6} {_pct(s.citations_found, s.citations_expected):>7} "
              f"{_pct(s.status_correct, s.citations_expected):>7} {_pct(s.mapping_correct, s.mapping_scored):>8} "
              f"{s.redlines_verified}/{s.redlines:<4} {s.tool_calls:>5} {s.latency_ms:>7}")
    print("\nSummary:")
    for k, v in summary.items():
        print(f"  {k:24} {v:.1%}" if isinstance(v, float) else f"  {k:24} {v}")
    problems = [(s.file, e) for s in scores for e in s.errors] + \
               [(s.file, f"fallback · {f}") for s in scores for f in s.fallback_steps]
    if problems:
        print("\nDetails:")
        for file, msg in problems:
            print(f"  {file}: {msg}")


def stub_gemini() -> None:
    """Force the deterministic fallbacks (no network, no cost)."""
    def not_configured():
        raise gemini_client.GeminiNotConfigured("evaluation in fallback mode")
    gemini_client.get_client = not_configured  # type: ignore[assignment]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=["fallback", "live"], default="fallback")
    parser.add_argument("--samples", nargs="*", help="sample ids from expected.json (default: all)")
    parser.add_argument("--formats", nargs="*", default=["pdf", "docx"])
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s - %(message)s")

    if args.mode == "fallback":
        stub_gemini()
    elif not gemini_client.is_configured():
        print("Live mode needs GEMINI_API_KEY (in .env or the environment).", file=sys.stderr)
        return 2

    expected = {k: v for k, v in json.loads(EXPECTED_FILE.read_text()).items() if not k.startswith("_")}
    samples = args.samples or list(expected)
    scores: list[DocScore] = []
    for sample in samples:
        for fmt in args.formats:
            path = SAMPLES_DIR / f"{expected[sample]['stem']}.{fmt}"
            if path.exists():
                print(f"  running {path.name} …", file=sys.stderr, flush=True)
                scores.append(score_document(sample, expected[sample], path))

    summary = summarise(scores)
    print_report(scores, summary, args.mode)
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"{args.mode}.json"
    out.write_text(json.dumps({
        "mode": args.mode, "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "models": {"extract": settings.model_extract, "reason": settings.model_reason,
                   "fallback": settings.model_fallback},
        "summary": summary, "documents": [asdict(s) for s in scores],
    }, indent=2))
    print(f"\nSaved {out.relative_to(BACKEND_DIR)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
