import { useEffect, useState } from "react";
import { api, saveFile } from "../api.js";
import { fmtLong } from "../dates.js";
import Icon from "./Icon.jsx";
import AuthorityChecks from "./AuthorityChecks.jsx";
import StatusChip, { CourtChip } from "./StatusChip.jsx";
import LawDiffDrawer, { LawDiffPanel } from "./LawDiffDrawer.jsx";
import PipelineTrace from "./PipelineTrace.jsx";
import { WatchThisCase } from "./WatchView.jsx";

// Static, so the sample cards render immediately (no flash or layout jump while /api/samples loads).
const SAMPLE_CARDS = [
  { id: "case1", title: "Anticipatory bail, Pune", tags: ["2023 offence", "Pre-BNSS vs Post-BNSS"],
    blurb: "Flip the FIR date and watch the procedural answer change." },
  { id: "case2", title: "Quashing petition, Bombay HC", tags: ["Post-July 2024", "BNS / BNSS"],
    blurb: "Every citation must move; IPC 377 has no equivalent." },
  { id: "writ1", title: "University re-entry writ", tags: ["UGC 2022–2023", "Academic"],
    blurb: "Beyond criminal law: superseded UGC instruments." },
  { id: "writ2", title: "Bombay HC attendance writ", tags: ["2025–26 Session", "SC Precedent Impact"],
    blurb: "Drafted before a binding Supreme Court order: see what to change and argue." },
];
// The Pune bail sample in two versions that differ only in the FIR date (the "one date changes the answer" demo).
const FIR_VERSIONS = [["case1", "FIR: 14 Nov 2023 (Pre-BNSS)"], ["case1b", "FIR: 20 Aug 2024 (Post-BNSS)"]];
const ACTION = ["Renumbered", "Changed", "Repealed / no equivalent", "Struck down", "Not in force"];
const FILTERS = [
  { id: "all", label: "All", test: () => true },
  { id: "action", label: "Action needed", test: (a) => ACTION.includes(a.status) },
  { id: "review", label: "Needs review", test: (a) => a.status === "Needs review" },
  { id: "old", label: "Old law", test: (a) => a.status === "Old law still applies" },
];
const fmt = (d) => d || "not found";
const keyOf = (a) => `${a.act}|${a.section}`;

function useIsDesktop() {
  const query = "(min-width: 1024px)";
  const [match, setMatch] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const onChange = () => setMatch(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return match;
}

// What the lawyer should cite, in words that match the status (never suggests a change the engine refused).
function citeText(a) {
  const target = a.new_act ? `${a.new_act} ${a.new_section}` : null;
  if (a.court_label === "Struck down") return "Do not rely on it";
  switch (a.status) {
    case "Not in force":
      return "Do not cite: not in force";
    case "Renumbered":
    case "Changed":
      return target || "See reason";
    case "Repealed / no equivalent":
      return "No equivalent: remove or reframe";
    case "Old law still applies":
      return `Keep ${a.act} ${a.section}`;
    case "Needs review":
      if (a.state_note) return "Check the state's own version";
      if (a.court_label) return "Check the court ruling";
      return target ? `${a.act} ${a.section} or ${target}: your court decides` : "Check manually";
    default:
      return "No change";
  }
}

// The sentence in the lawyer's document where this provision is cited (shown in the inspector).
function withContext(result, a) {
  const sec = a.section.replace(/\s/g, "").toUpperCase();
  const hit = result.case.citations.find((c) => c.section.replace(/\s/g, "").toUpperCase().endsWith(sec));
  return { act: a.act, section: a.section, context: hit?.context || null, state: result.case.state };
}

function defaultCitation(assessments) {
  const pick = assessments.find((a) => a.status === "Needs review")
    || assessments.find((a) => ACTION.includes(a.status)) || assessments[0];
  return pick ? { act: pick.act, section: pick.section } : null;
}

function VerifiedBadge({ redline }) {
  return redline.verified ? (
    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-verified ring-1 ring-emerald-200">
      <Icon name="shield" className="h-3.5 w-3.5" />Verified against the law data
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-xs font-semibold text-review ring-1 ring-amber-200">
      <Icon name="alert" className="h-3.5 w-3.5" />{redline.verification_note}
    </span>
  );
}

function DiffLines({ redline }) {
  return (
    <div className="font-serif text-[15px] leading-relaxed">
      <div className="flex bg-red-50">
        <span aria-hidden="true" className="w-8 shrink-0 select-none pt-2 text-center font-mono text-sm text-repealed">-</span>
        <p className="py-2 pr-3 text-red-900"><span className="sr-only">Replace: </span>{redline.original_text}</p>
      </div>
      <div className="flex bg-emerald-50">
        <span aria-hidden="true" className="w-8 shrink-0 select-none pt-2 text-center font-mono text-sm text-verified">+</span>
        <p className="py-2 pr-3 text-emerald-950"><span className="sr-only">With: </span>{redline.suggested_text}</p>
      </div>
    </div>
  );
}

// --- before a scan: upload + sample cases -------------------------------------------------------

function Dropzone({ disabled, onFile }) {
  const [over, setOver] = useState(false);
  return (
    <label
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files?.[0]; if (f) onFile(f); }}
      className={`flex min-h-64 cursor-pointer flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed p-8 text-center transition focus-within:outline focus-within:outline-2 focus-within:outline-blue-600 ${over ? "border-navy bg-slate-100" : "border-gray-300 bg-white hover:border-slate-400"}`}>
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-slate-100 text-navy"><Icon name="upload" className="h-6 w-6" /></span>
      <span className="font-serif text-xl font-semibold">Drop a case document here</span>
      <span className="text-sm text-slate-600">PDF, DOCX or TXT, up to 10 MB, or <span className="font-medium text-blue-700 underline">browse files</span></span>
      <input type="file" accept=".pdf,.docx,.txt" className="sr-only" disabled={disabled}
        onChange={(e) => { const f = e.target.files[0]; e.target.value = ""; if (f) onFile(f); }} />
    </label>
  );
}

function SampleCard({ card, available, disabled, onRun }) {
  return (
    <button onClick={onRun} disabled={disabled || !available}
      className="card group flex h-full flex-col p-4 text-left transition hover:border-slate-400 disabled:opacity-50">
      <span className="flex flex-wrap gap-1.5">
        {card.tags.map((t) => (
          <span key={t} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-700">{t}</span>
        ))}
      </span>
      <span className="mt-2 font-serif text-base font-semibold leading-snug">{card.title}</span>
      <span className="mt-1 flex-1 text-sm text-slate-600">{card.blurb}</span>
      <span className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-navy">
        Run sample<Icon name="arrowRight" className="h-4 w-4 transition group-hover:translate-x-0.5" />
      </span>
    </button>
  );
}

// The two ways a law changes, and what LexDiff tracks for each.
const PILLARS = [
  ["layers", "Legislation", "New Acts, amendments, repeals and changes a State makes for itself."],
  ["scale", "Precedent", "Sections struck down, read down or stayed, and judgments later overruled."],
];

// Measured or structural facts only: no logos, testimonials or certifications LexDiff does not have.
const PROOF = [
  ["shield", "100%", "accuracy on our benchmark set (dates, citations, statuses, new sections)"],
  ["edit", "Gemini", "reads your file and drafts every update; tested legal rules confirm which law applies"],
  ["check", "Every", "suggested change verified against the law data; anything unverified is flagged"],
  ["upload", "Never", "stored: uploaded files are processed in memory only"],
];

const PERSONAS = [
  ["scale", "Litigators & chambers", "Update bail, quashing and writ drafts in minutes, with the reason for every change."],
  ["briefcase", "Law firms", "One consistent, auditable check across every matter that cites the old codes."],
  ["layers", "Legal aid & law clinics", "Catch outdated citations without a research team."],
  ["info", "In-house legal teams", "Know which notices and complaints rely on repealed or renumbered law."],
];

const VS_CONVERTER = [
  ["Decides which law applies from the offence, FIR and filing dates", false],
  ["Keeps the IPC for offences before 1 July 2024 (Art. 20(1))", false],
  ["Flags contested transitions (High Court splits) instead of guessing", false],
  ["Verifies every suggested section before you see it", false],
  ["Explains what changed: punishment, bail, procedure, with the source", false],
  ["Tracks binding higher-court orders passed after you drafted", false],
  ["Warns when a judgment you cite has been overruled, stayed or changed", false],
];

function Hero({ available, disabled, onFile, onSample, onPricing }) {
  return (
    <div className="space-y-10">
      <section aria-labelledby="start" className="grid gap-6 lg:grid-cols-2">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-verified">For advocates, chambers and law firms</p>
          <h2 id="start" className="mt-1 font-serif text-[2rem] font-semibold leading-tight">
            Your case file, checked against the law that actually applies.
          </h2>
          <p className="mt-2 text-[15px] text-slate-600">
            The law changes in two ways: through legislation and through the higher courts. LexDiff checks every citation
            against both, using the dates in your case, and drafts verified corrections you accept or keep.
          </p>
          <ul className="mt-4 grid gap-3 sm:grid-cols-2">
            {PILLARS.map(([icon, name, text]) => (
              <li key={name} className="card flex gap-3 p-4">
                <Icon name={icon} className="mt-0.5 h-5 w-5 text-verified" />
                <p className="text-sm text-slate-600"><span className="block font-serif text-base font-semibold text-navy">{name}</span>{text}</p>
              </li>
            ))}
          </ul>
          <div className="mt-4 flex flex-wrap gap-2">
            <button onClick={onPricing} className="inline-flex items-center gap-1.5 rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-slate-700">
              Start free<Icon name="arrowRight" />
            </button>
            <button onClick={() => onSample(SAMPLE_CARDS[0])} disabled={disabled}
              className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-medium ring-1 ring-gray-300 hover:bg-white disabled:opacity-50">
              Try the Pune bail sample
            </button>
          </div>
          <div className="mt-5"><Dropzone disabled={disabled} onFile={onFile} /></div>
        </div>
        <div>
          <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-500">Or try a sample case</h3>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            {SAMPLE_CARDS.map((c) => (
              <SampleCard key={c.id} card={c} available={available.has(c.id)} disabled={disabled} onRun={() => onSample(c)} />
            ))}
          </div>
        </div>
      </section>

      <section aria-label="Why lawyers can trust it" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {PROOF.map(([icon, big, text]) => (
          <div key={text} className="card flex gap-3 p-4">
            <Icon name={icon} className="mt-1 h-5 w-5 text-verified" />
            <p className="text-sm text-slate-600"><span className="block font-serif text-xl font-semibold text-navy">{big}</span>{text}</p>
          </div>
        ))}
      </section>

      <section aria-labelledby="personas">
        <h3 id="personas" className="font-serif text-xl font-semibold">Who it&apos;s for</h3>
        <ul className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {PERSONAS.map(([icon, who, why]) => (
            <li key={who} className="card p-4">
              <Icon name={icon} className="h-5 w-5 text-navy" />
              <p className="mt-2 font-serif text-base font-semibold">{who}</p>
              <p className="mt-1 text-sm text-slate-600">{why}</p>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="vs" className="card p-5">
        <h3 id="vs" className="font-serif text-xl font-semibold">Not a code converter</h3>
        <p className="mt-1 text-sm text-slate-600">
          Section converters map IPC → BNS numbers. For a pending case that is often legally wrong. LexDiff decides what applies.
        </p>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm sm:min-w-[520px]">
            <thead className="text-xs uppercase tracking-wide text-slate-500">
              <tr><th className="py-2 pr-3 font-semibold">Capability</th><th className="px-3 text-center">Section converter</th><th className="px-3 text-center">LexDiff</th></tr>
            </thead>
            <tbody>
              {VS_CONVERTER.map(([cap, conv]) => (
                <tr key={cap} className="border-t border-gray-100">
                  <td className="py-2 pr-3">{cap}</td>
                  <td className="px-3 text-center">
                    {conv ? <Icon name="check" className="mx-auto h-4 w-4 text-verified" /> : <Icon name="x" className="mx-auto h-4 w-4 text-repealed" />}
                    <span className="sr-only">{conv ? "Yes" : "No"}</span>
                  </td>
                  <td className="px-3 text-center"><Icon name="check" className="mx-auto h-4 w-4 text-verified" /><span className="sr-only">Yes</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function ScanBar({ title, loading, available, onSample, onFile, onReset }) {
  return (
    <section className="card flex flex-wrap items-center gap-3 p-3">
      <span className="text-sm text-slate-500">Document</span>
      <span className="font-medium">{title}</span>
      <div className="ml-auto flex flex-wrap items-center gap-2">
        {SAMPLE_CARDS.map((c) => (
          <button key={c.id} onClick={() => onSample(c)} disabled={loading || !available.has(c.id)}
            aria-pressed={title === c.title}
            className={`rounded-md px-2.5 py-1 text-xs font-medium ring-1 disabled:opacity-50 ${title === c.title ? "bg-navy text-white ring-navy" : "ring-gray-300 hover:bg-slate-50"}`}>
            {c.title}
          </button>
        ))}
        <label className="inline-flex cursor-pointer items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium ring-1 ring-gray-300 hover:bg-slate-50 focus-within:outline focus-within:outline-2 focus-within:outline-blue-600">
          <Icon name="upload" className="h-3.5 w-3.5" />Upload
          <input type="file" accept=".pdf,.docx,.txt" className="sr-only" disabled={loading}
            onChange={(e) => { const f = e.target.files[0]; e.target.value = ""; if (f) onFile(f); }} />
        </label>
        <button onClick={onReset} disabled={loading} className="rounded-md px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100 disabled:opacity-50">
          New scan
        </button>
      </div>
    </section>
  );
}

// --- results --------------------------------------------------------------------------------------

function Kpi({ label, value, sub, icon, tone = "text-navy" }) {
  return (
    <div className="card p-4">
      <p className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-slate-500">
        <Icon name={icon} className="h-3.5 w-3.5" />{label}
      </p>
      <p className={`mt-1 font-serif text-2xl font-semibold ${tone}`}>{value}</p>
      <p className="text-xs text-slate-500">{sub}</p>
    </div>
  );
}

function KpiStrip({ result }) {
  const count = (s) => result.assessments.filter((a) => a.status === s).length;
  const review = count("Needs review");
  const checked = [...result.redlines, ...(result.review_previews || [])];
  const verified = checked.filter((r) => r.verified).length;
  return (
    <section aria-label="Summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Kpi icon="info" label="Citations audited" value={result.assessments.length} sub="unique provisions found" />
      <Kpi icon="edit" label="Changes · reviews" value={`${result.redlines.length} · ${review}`}
        sub={review ? "review items need your decision" : "suggested changes to accept or keep"} tone={review ? "text-review" : "text-navy"} />
      <Kpi icon="clock" label="Old law protected" value={count("Old law still applies")} sub="kept under Art. 20(1) / BNSS s.531" tone="text-oldlaw" />
      <Kpi icon="shield" label="Verification" value={checked.length ? `${verified}/${checked.length}` : "None needed"}
        sub={checked.length ? "suggested wordings verified against the law data" : "no wording to change"}
        tone={verified === checked.length ? "text-verified" : "text-review"} />
    </section>
  );
}

function FirToggle({ sampleId, loading, onSwitch }) {
  return (
    <div role="group" aria-label="Try the other FIR date" className="inline-flex flex-wrap rounded-lg bg-slate-100 p-1">
      {FIR_VERSIONS.map(([id, label]) => (
        <button key={id} onClick={() => sampleId !== id && onSwitch(id)} disabled={loading} aria-pressed={sampleId === id}
          className={`whitespace-nowrap rounded-md px-2.5 py-1 font-mono text-[11px] font-medium disabled:opacity-60 ${sampleId === id ? "bg-navy text-white shadow-sm" : "text-slate-700 hover:bg-white"}`}>
          {label}
        </button>
      ))}
    </div>
  );
}

function FactsBar({ facts, cached, firToggle }) {
  const offence = facts.offence_end_date ? `${facts.offence_date} to ${facts.offence_end_date}` : facts.offence_date;
  const items = [[facts.offence_end_date ? "Offence dates" : "Offence date", offence, true], ["FIR date", facts.fir_date, true],
    ["Filed on", facts.filing_date, true], ["State", facts.state], ["Stage", facts.case_stage]];
  return (
    <section aria-label="Case facts" className="card flex flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3">
      {items.map(([label, value, mono]) => (
        <div key={label} className={label === "FIR date" && firToggle ? "flex flex-wrap items-end gap-3" : ""}>
          <div>
            <p className="text-[11px] uppercase tracking-wide text-slate-500">{label}</p>
            <p className={`text-sm font-medium ${mono ? "font-mono" : ""} ${value ? "" : "text-slate-400"}`}>{fmt(value)}</p>
          </div>
          {label === "FIR date" && firToggle}
        </div>
      ))}
      {cached && <span className="ml-auto rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-600">cached result</span>}
    </section>
  );
}

function CitationsTable({ assessments, selectedKey, onSelect }) {
  const [filter, setFilter] = useState("all");
  const active = FILTERS.find((f) => f.id === filter);
  const rows = assessments.filter(active.test);
  return (
    <section className="card p-5" aria-labelledby="cites">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="cites" className="font-serif text-lg font-semibold">Citations</h2>
        <div role="group" aria-label="Filter citations" className="flex flex-wrap gap-1.5">
          {FILTERS.map((f) => {
            const n = assessments.filter(f.test).length;
            return (
              <button key={f.id} onClick={() => setFilter(f.id)} aria-pressed={filter === f.id}
                className={`rounded-full px-2.5 py-1 text-xs font-medium ring-1 ${filter === f.id ? "bg-navy text-white ring-navy" : "ring-gray-300 hover:bg-slate-50"}`}>
                {f.label} <span className="font-mono">{n}</span>
              </button>
            );
          })}
        </div>
      </div>
      <p className="mt-1 text-xs text-slate-500">Select a provision to see its history: what the legislature changed and what the courts changed.</p>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead className="text-xs uppercase tracking-wide text-slate-500">
            <tr><th className="py-2 pr-3">Provision</th><th className="pr-3">Status</th><th className="pr-3">What to cite</th><th>Why</th></tr>
          </thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={4} className="py-4 text-slate-500">No citations in this filter.</td></tr>}
            {rows.map((a) => {
              const selected = keyOf(a) === selectedKey;
              return (
                <tr key={keyOf(a)} className={`border-t border-gray-100 align-top ${selected ? "bg-slate-50" : ""}`}>
                  <td className={`py-3 pr-3 ${selected ? "border-l-2 border-navy pl-2" : "pl-2.5"}`}>
                    <button onClick={() => onSelect(a)} aria-current={selected ? "true" : undefined}
                      className="whitespace-nowrap text-left font-mono text-[13px] font-medium text-blue-700 underline-offset-2 hover:underline">
                      {a.act} {a.section}
                    </button>
                  </td>
                  <td className="space-y-1.5 py-3 pr-3">
                    <StatusChip status={a.status} />
                    {a.court_label && a.court_label !== a.status && <CourtChip label={a.court_label} />}
                  </td>
                  <td className="py-3 pr-3">{citeText(a)}</td>
                  <td className="py-3">
                    {a.reason}
                    {a.binding_note && <p className="mt-1 text-xs font-semibold text-review">{a.binding_note}</p>}
                    {[a.court_note, a.state_note, a.benefit_note].filter(Boolean).map((n) => (
                      <p key={n} className="mt-1 text-xs text-slate-600">{n}</p>
                    ))}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function PrecedentAlert({ alerts, onOpen }) {
  if (!alerts?.length) return null;
  return (
    <section aria-label="Higher-court precedent alert" className="space-y-2">
      {alerts.map((a) => (
        <div key={a.judgment_id} className="flex flex-wrap items-center gap-3 rounded-xl border-l-4 border-navy bg-white p-4 shadow-sm ring-1 ring-gray-200">
          <span className="rounded bg-navy px-2 py-1 font-mono text-[11px] font-semibold tracking-wide text-white">
            {a.binding_status === "BINDING_ART_141" ? "BINDING SC ORDER · ART. 141" : "BINDING HIGH COURT ORDER"}
          </span>
          <p className="min-w-60 flex-1 text-sm">
            <span className="font-semibold">{a.court}</span> passed <span className="font-serif italic">{a.case_title}</span>{" "}
            ({fmtLong(a.decision_date)}) after this document was drafted. {a.reasons[0]}
          </p>
          <button onClick={() => onOpen(a)} className="inline-flex items-center gap-1.5 rounded-lg bg-navy px-3 py-2 text-sm font-medium text-white hover:bg-slate-700">
            View precedent impact &amp; hearing strategy<Icon name="arrowRight" />
          </button>
        </div>
      ))}
    </section>
  );
}

const SPLIT_ACTS = ["CrPC", "BNSS", "IEA", "BSA"]; // BNSS s.531(2)(a)-type transition splits

// Explains why some citations were not changed. The High Court split message is only for criminal-procedure
// transition cases; documents governed by a binding precedent point to Precedent Impact instead.
function ReviewNotice({ assessments, previews, alerts = [], onOpenPrecedent }) {
  const review = assessments.filter((a) => a.status === "Needs review");
  if (!review.length) return null;
  const split = review.filter((a) => SPLIT_ACTS.includes(a.act) && a.binding_note);
  const known = (a) => a.new_act || a.sources?.length > 0;  // in the law data; something else leaves it open
  const open = review.filter((a) => !split.includes(a) && known(a));
  const other = review.filter((a) => !split.includes(a) && !known(a));
  const binding = split.find((a) => a.binding_note)?.binding_note;
  const alert = alerts[0];
  return (
    <div className="mt-3 space-y-3 rounded-lg bg-amber-50 p-4 text-sm text-amber-950 ring-1 ring-amber-200">
      <p className="flex gap-2 font-semibold">
        <Icon name="scale" className="mt-0.5 h-4 w-4 text-review" />
        {review.length} citation{review.length > 1 ? "s are" : " is"} not changed automatically
      </p>
      {split.length > 0 && (
        <div>
          <p>
            For these facts the law is unsettled ({split.map((a) => `${a.act} ${a.section}`).join(", ")}): High Courts differ
            on whether the old or the new code applies. Confirm your High Court&apos;s position before changing the draft.
            {binding && <> {binding}</>}
          </p>
        {previews.length > 0 && (
          <details className="mt-3">
            <summary className="cursor-pointer font-medium">Preview the wording if your court applies the new code</summary>
            <ul className="mt-2 space-y-3">
              {previews.map((r, i) => (
                <li key={i} className="overflow-hidden rounded-lg bg-white ring-1 ring-amber-200">
                  <div className="flex flex-wrap items-center gap-2 px-3 py-2 text-xs font-semibold">
                    <span className="font-mono">{r.act} {r.section}</span><VerifiedBadge redline={r} />
                  </div>
                  <DiffLines redline={r} />
                </li>
              ))}
            </ul>
            <p className="mt-2 text-xs">Preview only: included in the report&apos;s Needs Lawyer Review section, never applied automatically.</p>
          </details>
        )}
        </div>
      )}
      {alert && (
        <div className="flex flex-wrap items-center gap-3">
          <p className="min-w-60 flex-1">
            Governed by binding {alert.court} precedent (<span className="font-serif italic">{alert.case_title}</span>,{" "}
            {fmtLong(alert.decision_date)}). Open Precedent Impact to apply the petition updates and oral arguments.
          </p>
          {onOpenPrecedent && (
            <button onClick={() => onOpenPrecedent(alert)} className="inline-flex items-center gap-1 rounded-md bg-navy px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700">
              Open Precedent Impact<Icon name="arrowRight" className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      )}
      {open.length > 0 && (
        <p>
          {open.map((a) => `${a.act} ${a.section}`).join(", ")}: check {open.length > 1 ? "these" : "this"} before filing.
          The reason is beside {open.length > 1 ? "each citation" : "the citation"} in the table.
        </p>
      )}
      {other.length > 0 && (
        <p>
          {other.map((a) => `${a.act} ${a.section}`).join(", ")}: {other.length > 1 ? "these provisions are" : "this provision is"} not
          in LexDiff&apos;s verified law data yet, so check {other.length > 1 ? "them" : "it"} against the bare text before filing.
        </p>
      )}
    </div>
  );
}

function RedlineCard({ redline, decision, onDecide }) {
  return (
    <li className="overflow-hidden rounded-lg border border-gray-200">
      <div className="flex flex-wrap items-center gap-2 border-b border-gray-200 bg-slate-50 px-3 py-2 text-sm">
        <span className="font-mono font-semibold">{redline.act} {redline.section}</span>
        <VerifiedBadge redline={redline} />
      </div>
      <DiffLines redline={redline} />
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-gray-200 px-3 py-2">
        <p className="text-xs text-slate-600">{redline.explanation}</p>
        <div className="flex gap-2" role="group" aria-label={`Decision for ${redline.act} ${redline.section}`}>
          {[["accept", "Accept edit", "check", "bg-verified ring-verified"], ["reject", "Keep original", "x", "bg-repealed ring-repealed"]].map(
            ([d, label, icon, on]) => (
              <button key={d} aria-pressed={decision === d} onClick={() => onDecide(d)}
                className={`inline-flex items-center gap-1 whitespace-nowrap rounded-md px-3 py-1 text-sm font-medium ring-1 ${decision === d ? `${on} text-white` : "ring-gray-300 hover:bg-slate-50"}`}>
                <Icon name={icon} />{label}
              </button>
            ))}
        </div>
      </div>
    </li>
  );
}

const SCAN_STAGES = ["Reading the document", "Finding every citation and date", "Applying the law in force on those dates",
  "Drafting and verifying changes"];

// Shows the pipeline stages while a scan runs (time-based; the result replaces it as soon as it arrives).
function ScanProgress() {
  const [stage, setStage] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setStage((s) => Math.min(s + 1, SCAN_STAGES.length - 1)), 1400);
    return () => clearInterval(t);
  }, []);
  return (
    <section role="status" aria-label="Scan in progress" className="card p-5">
      <p className="font-serif text-base font-semibold">Checking your document</p>
      <ol className="mt-3 space-y-2 text-sm">
        {SCAN_STAGES.map((label, i) => (
          <li key={label} className={`flex items-center gap-2 ${i > stage ? "text-slate-400" : ""}`}>
            {i < stage ? <Icon name="check" className="h-4 w-4 text-verified" />
              : i === stage ? <Icon name="retry" className="h-4 w-4 animate-spin text-navy" />
                : <span className="h-4 w-4 rounded-full border border-gray-300" aria-hidden="true" />}
            {label}
          </li>
        ))}
      </ol>
    </section>
  );
}

// What went into the Word file, and what the lawyer still has to do by hand.
function trackedMessage({ placed, total, unplaced, remaining }) {
  const parts = [`${placed} of ${total} accepted change${total > 1 ? "s" : ""} added as tracked changes.`];
  if (unplaced.length) parts.push(`Not found in the file, so make by hand: ${unplaced.join(", ")}.`);
  if (remaining) parts.push(`${remaining} other mention${remaining > 1 ? "s" : ""} of these sections still use${remaining > 1 ? "" : "s"} the old number.`);
  return parts.join(" ");
}

function ExportBar({ accepted, kept, total, reviewCount, exporting, onExport, onTracked, canTrack, tracked, error }) {
  const undecided = total - accepted - kept;
  return (
    <div className="sticky bottom-4 z-10 card flex flex-wrap items-center justify-between gap-3 p-3">
      <div className="text-sm" aria-live="polite">
        {total ? (
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span><span className="font-mono font-semibold text-verified">{accepted}</span> accepted</span>
            <span><span className="font-mono font-semibold">{kept}</span> kept original</span>
            <span className={undecided ? "text-review" : "text-slate-500"}>
              <span className="font-mono font-semibold">{undecided}</span> undecided
            </span>
          </p>
        ) : <p>No automatic changes</p>}
        <p className="text-xs text-slate-500">
          {undecided > 0 ? "Undecided changes are left out of the report. " : ""}
          {reviewCount > 0 ? `${reviewCount} review item${reviewCount > 1 ? "s" : ""} included in the report.` : ""}
          {total > 0 && !canTrack ? " Upload the Word file (.docx) to get tracked changes." : ""}
        </p>
      </div>
      {error && <p role="alert" className="text-sm text-repealed">Could not export: {error}</p>}
      <div className="flex flex-wrap gap-2">
        {total > 0 && canTrack && (
          <button onClick={onTracked} disabled={exporting || !accepted}
            title={accepted ? undefined : "Accept at least one change first"}
            className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-medium text-navy ring-1 ring-navy hover:bg-slate-50 disabled:opacity-50">
            <Icon name="download" />My Word file with tracked changes
          </button>
        )}
        <button onClick={onExport} disabled={exporting}
          className="inline-flex items-center gap-1.5 rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50">
          <Icon name="download" />{exporting ? "Preparing…" : "Export redline report (.docx)"}
        </button>
      </div>
      {tracked && <p role="status" className="w-full text-sm text-slate-700">{trackedMessage(tracked)}</p>}
    </div>
  );
}

// `initialResult` is only for rendering tests; the app starts empty.
export default function ScannerView({ initialResult = null, onOpenPrecedent = () => {}, onOpenPricing = () => {},
  requireSignIn = (_reason, then) => then() }) {
  const isDesktop = useIsDesktop();
  const [available, setAvailable] = useState(() => new Set(SAMPLE_CARDS.map((c) => c.id)));
  const [result, setResult] = useState(initialResult);
  const [title, setTitle] = useState("");
  const [sampleId, setSampleId] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [decisions, setDecisions] = useState({});
  const [selected, setSelected] = useState(null);      // desktop inspector
  const [drawerCitation, setDrawerCitation] = useState(null); // small screens
  const [exportError, setExportError] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [file, setFile] = useState(null);       // the uploaded file, kept in this browser tab for tracked changes
  const [tracked, setTracked] = useState(null); // what the last tracked-changes export placed

  useEffect(() => {
    api.samples().then((list) => setAvailable(new Set(list.filter((s) => s.available).map((s) => s.id)))).catch(() => {});
  }, []);

  async function run(label, fn, { keepResult = false } = {}) {
    setLoading(true); setError(null); setExportError(null); setTracked(null); setDecisions({}); setTitle(label);
    if (!keepResult) setResult(null);
    setSelected(null); setDrawerCitation(null);
    try {
      const r = await fn();
      setResult(r);
      const first = defaultCitation(r.assessments);
      setSelected(first && withContext(r, first));
    } catch (e) { setError(e.message); } finally { setLoading(false); }
  }
  const runSample = (c) => { setSampleId(c.id); setFile(null); run(c.title, () => api.analyzeSample(c.id)); };
  const switchFir = (id) => { setSampleId(id); run(SAMPLE_CARDS[0].title, () => api.analyzeSample(id), { keepResult: true }); };
  const firToggle = ["case1", "case1b"].includes(sampleId)
    ? <FirToggle sampleId={sampleId} loading={loading} onSwitch={switchFir} /> : null;
  const runFile = (f) => requireSignIn("Sign in to check your own document. It will start as soon as you are signed in.",
    () => { setSampleId(null); setFile(f); run(f.name, () => api.analyzeFile(f)); });
  const openPrecedent = (alert) => onOpenPrecedent(sampleId
    ? { sample_id: sampleId, judgment_id: alert.judgment_id, title }
    : { case: result.case, document_text: result.case.citations.map((c) => c.context).join("\n"), judgment_id: alert.judgment_id, title });
  const reset = () => { setResult(null); setFile(null); setTitle(""); setError(null); setSelected(null); };
  const select = (a) => {
    const c = withContext(result, a);
    return isDesktop ? setSelected(c) : setDrawerCitation(c);
  };

  async function download(getFile) {
    setExportError(null); setTracked(null); setExporting(true);
    try {
      const out = await getFile(result.redlines.filter((_, i) => decisions[i] === "accept"));
      saveFile(out);
      setTracked(out.summary || null);
    } catch (e) {
      setExportError(e.message);
    } finally {
      setExporting(false);
    }
  }

  const exportReport = () => download((accepted) => api.exportDocx({
    title, source_name: title, report_type: "redline",
    assessments: result.assessments, accepted, previews: result.review_previews || [], state: result.case.state,
  }));
  const exportTracked = () => download((accepted) => api.exportTracked({ file, sampleId, accepted }));

  const reviewCount = result ? result.assessments.filter((a) => a.status === "Needs review").length : 0;
  const acceptedCount = Object.values(decisions).filter((d) => d === "accept").length;
  const selectedKey = selected ? keyOf(selected) : null;

  return (
    <div className="space-y-6">
      {title
        ? <ScanBar title={title} loading={loading} available={available} onSample={runSample} onFile={runFile} onReset={reset} />
        : <Hero available={available} disabled={loading} onFile={runFile} onSample={runSample} onPricing={onOpenPricing} />}

      {loading && !result && <ScanProgress />}
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-repealed">Could not analyse the document: {error}</p>}

      {result && (
        <>
          {result.warnings?.length > 0 && (
            <section role="status" aria-label="Warnings" className="rounded-xl bg-amber-50 p-4 text-sm text-amber-950 ring-1 ring-amber-200">
              <ul className="space-y-1">
                {result.warnings.map((w) => <li key={w} className="flex gap-2"><Icon name="alert" className="mt-0.5 h-4 w-4 text-review" />{w}</li>)}
              </ul>
            </section>
          )}
          <KpiStrip result={result} />
          <PrecedentAlert alerts={result.precedent_alerts} onOpen={openPrecedent} />
          <AuthorityChecks report={result.authorities} />
          <FactsBar facts={result.case} cached={result.cached} firToggle={firToggle} />

          <div className="grid items-start gap-6 lg:grid-cols-12">
            <div className="space-y-6 pb-24 lg:col-span-7">
              <CitationsTable assessments={result.assessments} selectedKey={isDesktop ? selectedKey : null} onSelect={select} />

              <section className="card p-5" aria-labelledby="redlines">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 id="redlines" className="font-serif text-lg font-semibold">Suggested changes</h2>
                  {result.redlines.some((r) => r.verified) && (
                    <button onClick={() => setDecisions(Object.fromEntries(result.redlines.map((r, i) => [i, r.verified ? "accept" : decisions[i]])))}
                      className="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium ring-1 ring-gray-300 hover:bg-slate-50">
                      <Icon name="check" className="h-3.5 w-3.5" />Accept all verified
                    </button>
                  )}
                </div>
                <ReviewNotice assessments={result.assessments} previews={result.review_previews || []}
                  alerts={result.precedent_alerts || []} onOpenPrecedent={openPrecedent} />
                {result.redlines.length === 0 && (
                  <p className="mt-3 text-sm text-slate-600">
                    {reviewCount ? "No automatic changes: the other citations stay as they are (see each status)."
                      : "No changes needed: every citation is correct for these facts."}
                  </p>
                )}
                <ul className="mt-3 space-y-4">
                  {result.redlines.map((r, i) => (
                    <RedlineCard key={i} redline={r} decision={decisions[i]} onDecide={(d) => setDecisions({ ...decisions, [i]: d })} />
                  ))}
                </ul>
              </section>

              <ExportBar accepted={acceptedCount} kept={Object.values(decisions).filter((d) => d === "reject").length}
                total={result.redlines.length} reviewCount={reviewCount}
                exporting={exporting} onExport={exportReport} error={exportError}
                onTracked={exportTracked} canTrack={Boolean(sampleId) || /\.docx$/i.test(file?.name || "")} tracked={tracked} />
            </div>

            {isDesktop && (
              <aside className="lg:col-span-5 lg:sticky lg:top-20" aria-labelledby="inspector">
                <div className="card max-h-[calc(100vh-6.5rem)] overflow-y-auto p-5">
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Law Diff</p>
                  <h2 id="inspector" className="font-serif text-lg font-semibold">
                    {selected ? <>What changed: <span className="font-mono text-base">{selected.act} {selected.section}</span></> : "What changed"}
                  </h2>
                  <div className="mt-3"><LawDiffPanel citation={selected} /></div>
                </div>
              </aside>
            )}
          </div>

          <WatchThisCase key={result.audit_trace.length + title} result={result} requireSignIn={requireSignIn} />
          <PipelineTrace steps={result.audit_trace} totalMs={result.total_latency_ms} cached={result.cached} />
        </>
      )}
      {!isDesktop && <LawDiffDrawer citation={drawerCitation} onClose={() => setDrawerCitation(null)} />}
    </div>
  );
}
