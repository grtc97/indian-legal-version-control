const STEPS = [
  ["Upload or pick a sample", "PDF read natively by Gemini; DOCX converted to text", "Cloud Run (asia-south1)"],
  ["Extract facts and citations", "Structured output with a strict schema: sections, offence / FIR / filing dates, state, stage", "Gemini Flash"],
  ["Decide which law applies", "Deterministic rules: 1 July 2024 transition, BNSS s.531, binding High Court per state", "Applicability Engine (Python, unit-tested)"],
  ["Look up the law", "Gemini calls the lookup_section tool to fetch verified provision data", "Gemini function calling + BigQuery"],
  ["Draft redlines", "One batched call for all citations; keeps the lawyer's sentence, changes only what the law requires", "Gemini + fallback model chain"],
  ["Verify", "Any section not in the verified data is flagged; engine decisions cannot be overridden", "Verifier"],
  ["Lawyer decides", "Accept or reject each change; export a .docx redline report with a Needs Lawyer Review section", "LexDiff UI"],
  ["See what ran", "Every scan shows a Pipeline Trace: model ID, lookup_section calls, BigQuery vs CSV, verifier result, latency", "Audit trace"],
];

export default function HowItWorks() {
  return (
    <div className="space-y-6">
      <section className="card p-5">
        <h2 className="font-serif text-2xl font-semibold">How LexDiff works</h2>
        <p className="mt-1 text-sm text-slate-600">From an uploaded case file to a verified redline report, and the Google service behind each step.</p>
        <ol className="mt-4 space-y-3">
          {STEPS.map(([title, detail, tech], i) => (
            <li key={title} className="flex gap-4 rounded-lg border border-gray-200 bg-white p-4">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-navy font-mono text-sm font-bold text-white">{i + 1}</span>
              <div className="flex-1">
                <h3 className="font-serif text-base font-semibold">{title}</h3>
                <p className="text-sm text-slate-600">{detail}</p>
              </div>
              <span className="self-center rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-900 ring-1 ring-blue-200">{tech}</span>
            </li>
          ))}
        </ol>
      </section>
      <section className="grid gap-4 md:grid-cols-2" aria-label="Other modules">
        {[
          ["Precedent Impact (higher-court radar)",
            "Deterministic matcher for binding force (Supreme Court under Art. 141; same-state High Court binding, other High Courts persuasive) → Gemini function calling with lookup_judgment() → programmatic citation verifier → petition redlines and a next-hearing argument brief.",
            "Rules + Gemini function calling"],
          ["Jurisdiction Comparator",
            "Sourced state-law comparison matrix (Bihar vs Uttar Pradesh liquor law, with Bihar's amendment versions) + a Gemini drafting-impact note for the chosen direction, grounded only on that data.",
            "Sourced data + Gemini"],
        ].map(([t, d, tech]) => (
          <div key={t} className="card p-5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <h3 className="font-serif text-base font-semibold">{t}</h3>
              <span className="rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-900 ring-1 ring-blue-200">{tech}</span>
            </div>
            <p className="mt-2 text-sm text-slate-600">{d}</p>
          </div>
        ))}
      </section>
      <section className="grid gap-4 md:grid-cols-3">
        {[
          ["Built with", "Google AI Studio (prompts), Google Antigravity (build), Google Agent Skills (.agents/skills)"],
          ["Runs on", "Cloud Run · BigQuery · Secret Manager · Cloud Build, in Mumbai (asia-south1)"],
          ["Production resilience & auditability", "Deterministic legal core with automatic fallbacks (bundled law data, rule-based extraction and drafting, backup Gemini models), so a brief audit never stops. Every suggested change is checked against the law data, anything unverified is flagged, and every scan keeps an audit trace."],
        ].map(([t, d]) => (
          <div key={t} className="card p-4">
            <h3 className="font-serif text-base font-semibold">{t}</h3>
            <p className="mt-1 text-sm text-slate-600">{d}</p>
          </div>
        ))}
      </section>
    </div>
  );
}
