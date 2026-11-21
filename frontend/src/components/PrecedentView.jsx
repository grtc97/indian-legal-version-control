import { useEffect, useState } from "react";
import { api, saveFile } from "../api.js";
import Icon from "./Icon.jsx";
import PipelineTrace from "./PipelineTrace.jsx";

const STATUS_BADGE = {
  BINDING_ART_141: ["Binding · Art. 141", "bg-navy text-white ring-navy"],
  BINDING_HC: ["Binding in state", "bg-emerald-50 text-verified ring-emerald-200"],
  PERSUASIVE_ONLY: ["Persuasive only", "bg-amber-50 text-review ring-amber-200"],
};
const DEMO_CASES = [{ id: "writ2", label: "Bombay HC writ, pre-SC order (12 Jun 2026)" }];
const fmtDate = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

function Badge({ status }) {
  const [label, cls] = STATUS_BADGE[status] || STATUS_BADGE.PERSUASIVE_ONLY;
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${cls}`}>{label}</span>;
}

function SourceLink({ url, label = "Source" }) {
  if (!url) return null;
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs font-medium text-blue-700 underline-offset-2 hover:underline">
      {label}<Icon name="external" className="h-3 w-3" /><span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

// Delhi HC (persuasive in Maharashtra) → Supreme Court (binding) → Bombay HC (applied it), from data/judgments.json.
function PrecedentChain({ data }) {
  const sc = data.judgments.find((j) => j.court_level === "SC");
  if (!sc) return null;
  const earlier = sc.background_timeline.find((e) => e.court_level === "HC");
  const later = data.judgments.find((j) => j.applied_precedent_id === sc.id);
  const nodes = [
    earlier && { date: earlier.date, court: earlier.court, title: earlier.case_title, sub: earlier.citation, status: "PERSUASIVE_ONLY", note: "Persuasive in Maharashtra" },
    { date: sc.decision_date, court: sc.court, title: sc.case_title, sub: sc.case_number, status: "BINDING_ART_141", url: sc.source_url, note: "Binds every court" },
    later && { date: later.decision_date, court: later.court, title: later.case_title, sub: later.citation, status: "BINDING_HC", url: later.source_url, note: "Applied to students in Pune" },
  ].filter(Boolean);
  return (
    <ol className="grid gap-3 md:grid-cols-3" aria-label="Precedent chain">
      {nodes.map((n, i) => (
        <li key={n.title} className="relative">
          <div className={`card h-full p-4 ${n.status === "BINDING_ART_141" ? "ring-2 ring-navy" : ""}`}>
            <p className="font-mono text-xs text-slate-500">{fmtDate(n.date)} · {n.court}</p>
            <p className="mt-1 font-serif text-[15px] font-semibold leading-snug">{n.title}</p>
            {n.sub && <p className="mt-0.5 font-mono text-[11px] text-slate-500">{n.sub}</p>}
            <div className="mt-2 flex flex-wrap items-center gap-2"><Badge status={n.status} /><span className="text-xs text-slate-600">{n.note}</span></div>
            <div className="mt-2"><SourceLink url={n.url} /></div>
          </div>
          {i < nodes.length - 1 && (
            <Icon name="arrowRight" className="absolute -right-3 top-1/2 hidden h-5 w-5 -translate-y-1/2 text-slate-400 md:block" />
          )}
        </li>
      ))}
    </ol>
  );
}

function CardBadge({ card }) {
  return card.verified ? (
    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-verified ring-1 ring-emerald-200">
      <Icon name="shield" className="h-3.5 w-3.5" />Verified against judgment record
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 text-xs font-semibold text-repealed ring-1 ring-red-200">
      <Icon name="ban" className="h-3.5 w-3.5" />{card.verification_note}
    </span>
  );
}

function UpdateCard({ update, decision, onDecide }) {
  return (
    <li className="overflow-hidden rounded-lg border border-gray-200 bg-white">
      <div className="flex flex-wrap items-center gap-2 border-b border-gray-200 bg-slate-50 px-3 py-2 text-sm">
        <span className="font-semibold">{update.title}</span><CardBadge card={update} />
      </div>
      <div className="font-serif text-[15px] leading-relaxed">
        {update.original_text && (
          <div className="flex bg-red-50">
            <span aria-hidden="true" className="w-8 shrink-0 select-none pt-2 text-center font-mono text-sm text-repealed">-</span>
            <p className="py-2 pr-3 text-red-900"><span className="sr-only">Replace: </span>{update.original_text}</p>
          </div>
        )}
        <div className="flex bg-emerald-50">
          <span aria-hidden="true" className="w-8 shrink-0 select-none pt-2 text-center font-mono text-sm text-verified">+</span>
          <p className="py-2 pr-3 text-emerald-950"><span className="sr-only">{update.original_text ? "With: " : "Insert: "}</span>{update.suggested_text}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-gray-200 px-3 py-2">
        <p className="text-xs text-slate-600">{update.explanation}</p>
        <div className="flex gap-2" role="group" aria-label={`Decision for ${update.title}`}>
          {[["accept", "Accept", "check", "bg-verified ring-verified"], ["reject", "Reject", "x", "bg-repealed ring-repealed"]].map(([d, label, icon, on]) => (
            <button key={d} aria-pressed={decision === d} disabled={!update.verified} onClick={() => onDecide(d)}
              className={`inline-flex items-center gap-1 rounded-md px-3 py-1 text-sm font-medium ring-1 disabled:opacity-40 ${decision === d ? `${on} text-white` : "ring-gray-300 hover:bg-slate-50"}`}>
              <Icon name={icon} />{label}
            </button>
          ))}
        </div>
      </div>
    </li>
  );
}

function ArgumentCard({ arg, index }) {
  const rows = [["Submission", arg.argument_script], ["Likely respondent objection", arg.anticipated_objection], ["Rebuttal", arg.rebuttal]];
  return (
    <li className="card p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h4 className="font-serif text-base font-semibold"><span className="font-mono text-sm text-slate-500">{index}.</span> {arg.point_title}</h4>
        <CardBadge card={arg} />
      </div>
      <dl className="mt-2 space-y-2 text-sm">
        {rows.map(([label, text]) => (
          <div key={label}>
            <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
            <dd className="leading-relaxed">{text}</dd>
          </div>
        ))}
        <div>
          <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Cited authority</dt>
          <dd className="font-serif italic">{arg.authority_cited}</dd>
        </div>
      </dl>
    </li>
  );
}

// `initialJudgments` / `initialImpact` are only for rendering tests; the app loads both from the API.
export default function PrecedentView({ request, initialJudgments = null, initialImpact = null }) {
  const [judgments, setJudgments] = useState(initialJudgments);
  const [caseId, setCaseId] = useState(DEMO_CASES[0].id);
  const [impact, setImpact] = useState(initialImpact);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [decisions, setDecisions] = useState({});
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState(null);

  useEffect(() => { api.judgments().then(setJudgments).catch((e) => setError(e.message)); }, []);

  async function apply(payload) {
    setLoading(true); setError(null); setImpact(null); setDecisions({}); setExportError(null);
    try { setImpact(await api.precedentImpact(payload)); } catch (e) { setError(e.message); } finally { setLoading(false); }
  }
  // Opened from a Case File Updater alert: run the analysis for that document straight away.
  useEffect(() => { if (request) apply(request); }, [request]); // eslint-disable-line react-hooks/exhaustive-deps

  async function exportBrief() {
    setExporting(true); setExportError(null);
    try {
      const title = request?.title || DEMO_CASES.find((c) => c.id === caseId)?.label || "Precedent Impact";
      saveFile(await api.exportDocx({
        title, source_name: title, report_type: "precedent",
        assessments: impact.assessments, accepted: [], previews: [],
        precedent_title: impact.match.case_title,
        precedent_updates: impact.document_updates.filter((_, i) => decisions[i] === "accept"),
        hearing_arguments: impact.next_hearing_arguments.filter((a) => a.verified),
      }));
    } catch (e) { setExportError(e.message); } finally { setExporting(false); }
  }

  const sc = judgments?.judgments.find((j) => j.court_level === "SC");
  const accepted = Object.values(decisions).filter((d) => d === "accept").length;
  return (
    <div className="space-y-6">
      <section className="card p-5">
        <h2 className="font-serif text-2xl font-semibold">Precedent Impact</h2>
        <p className="mt-1 text-sm text-slate-600">
          When a binding higher-court order arrives after your petition was drafted: what it changes, the petition updates to make,
          and the arguments for the next hearing. Matching and binding force are decided by rules; every citation is verified
          against LexDiff&apos;s judgment records.
        </p>
        <div className="mt-4">{judgments ? <PrecedentChain data={judgments} /> : <p role="status" className="text-sm text-slate-500">Loading judgment records…</p>}</div>
      </section>

      <section className="card flex flex-wrap items-end gap-3 p-4" aria-label="Apply a judgment">
        <label className="min-w-0 max-w-full text-sm">
          <span className="block text-xs font-semibold uppercase tracking-wide text-slate-500">Pending case</span>
          <select value={caseId} onChange={(e) => setCaseId(e.target.value)} className="mt-1 w-full max-w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm">
            {DEMO_CASES.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
        </label>
        <button onClick={() => apply({ sample_id: caseId, judgment_id: sc?.id })} disabled={loading || !sc}
          className="inline-flex items-center gap-1.5 rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50">
          <Icon name="scale" />Apply SC order{sc ? ` (${sc.case_title.split(" v.")[0]}, ${fmtDate(sc.decision_date)})` : ""}
        </button>
        {request?.title && <span className="text-xs text-slate-500">Opened from your scan: {request.title}</span>}
      </section>

      {loading && <p role="status" className="card flex items-center gap-2 p-4 text-slate-600"><Icon name="retry" className="h-4 w-4 animate-spin" />Applying the order to the petition…</p>}
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-repealed">{error}</p>}

      {impact && (
        <>
          <section className="card p-5" aria-labelledby="why">
            <div className="flex flex-wrap items-center gap-2">
              <h3 id="why" className="font-serif text-lg font-semibold">Why this changes your case</h3>
              <Badge status={impact.match.binding_status} />
            </div>
            <p className="mt-2 leading-relaxed">{impact.why_it_impacts_case}</p>
            <p className="mt-3 rounded-lg bg-slate-50 p-3 text-sm leading-relaxed text-slate-700 ring-1 ring-gray-200">
              <span className="font-semibold">Binding hierarchy: </span>{impact.binding_hierarchy_note}
            </p>
            <ul className="mt-2 space-y-0.5 text-xs text-slate-500">{impact.match.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          </section>

          <div className="grid items-start gap-6 lg:grid-cols-12">
            <section className="space-y-4 lg:col-span-7" aria-labelledby="updates">
              <h3 id="updates" className="font-serif text-lg font-semibold">Petition updates</h3>
              <ul className="space-y-4">
                {impact.document_updates.map((u, i) => (
                  <UpdateCard key={u.title} update={u} decision={decisions[i]} onDecide={(d) => setDecisions({ ...decisions, [i]: d })} />
                ))}
              </ul>
              <div className="sticky bottom-4 card flex flex-wrap items-center justify-between gap-3 p-3">
                <p className="text-sm" aria-live="polite">
                  <span className="font-mono font-semibold">{accepted}</span> of <span className="font-mono">{impact.document_updates.length}</span> updates accepted
                  <span className="text-slate-500"> · {impact.next_hearing_arguments.filter((a) => a.verified).length} arguments included</span>
                </p>
                {exportError && <p role="alert" className="text-sm text-repealed">Could not export: {exportError}</p>}
                <button onClick={exportBrief} disabled={exporting}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50">
                  <Icon name="download" />{exporting ? "Preparing…" : "Export updated brief & arguments (.docx)"}
                </button>
              </div>
            </section>

            <section className="space-y-4 lg:col-span-5" aria-labelledby="args">
              <h3 id="args" className="font-serif text-lg font-semibold">Next-hearing oral arguments</h3>
              <ol className="space-y-4">{impact.next_hearing_arguments.map((a, i) => <ArgumentCard key={a.point_title} arg={a} index={i + 1} />)}</ol>
              {impact.subsequent_hc_outcome && (
                <details className="card p-4">
                  <summary className="cursor-pointer font-serif text-base font-semibold">
                    Real-world confirmation: {impact.subsequent_hc_outcome.court} ({fmtDate(impact.subsequent_hc_outcome.decision_date)})
                  </summary>
                  <p className="mt-2 font-serif font-semibold">{impact.subsequent_hc_outcome.case_title}</p>
                  <p className="font-mono text-[11px] text-slate-500">
                    {impact.subsequent_hc_outcome.case_number} · {impact.subsequent_hc_outcome.citation}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">{impact.subsequent_hc_outcome.bench}</p>
                  <p className="mt-2 text-sm leading-relaxed">{impact.subsequent_hc_outcome.holding_summary}</p>
                  <div className="mt-2"><SourceLink url={impact.subsequent_hc_outcome.source_url} label="Read the order report" /></div>
                </details>
              )}
            </section>
          </div>

          <PipelineTrace steps={impact.audit_trace} totalMs={impact.total_latency_ms} cached={impact.cached} />
        </>
      )}
    </div>
  );
}
