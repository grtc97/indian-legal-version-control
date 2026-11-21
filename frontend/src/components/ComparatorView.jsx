import { useEffect, useState } from "react";
import { api } from "../api.js";
import Icon from "./Icon.jsx";
import Markdown from "./Markdown.jsx";

// Visual identity per state. Only labels that follow directly from the sourced "regime" field.
const STATE_STYLE = {
  BR: { tag: "Total prohibition (dry state)", border: "border-t-repealed", badge: "bg-red-50 text-repealed ring-red-200" },
  UP: { tag: "Licensed excise (wet state)", border: "border-t-verified", badge: "bg-emerald-50 text-verified ring-emerald-200" },
};

const DIRECTIONS = [
  { from: "BR", to: "UP", fromName: "Bihar", toName: "Uttar Pradesh" },
  { from: "UP", to: "BR", fromName: "Uttar Pradesh", toName: "Bihar" },
];

function SourceLinks({ sources = [] }) {
  return (
    <ul className="space-y-1">
      {sources.map((s) => (
        <li key={s.url}>
          <a href={s.url} target="_blank" rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-blue-700 underline-offset-2 hover:underline">
            {s.label}<Icon name="external" className="h-3 w-3" /><span className="sr-only">(opens in a new tab)</span>
          </a>
        </li>
      ))}
    </ul>
  );
}

const ROWS = [
  ["Legal status", (s) => s.regime],
  ["Governing statute", (s) => <span className="font-serif">{s.law}</span>],
  ["Key provisions", (s) => (
    <ul className="space-y-1">
      {s.key_sections.map((k) => <li key={k.section}><span className="font-mono font-semibold">{k.section}</span> {k.subject}</li>)}
    </ul>
  )],
  ["Penalty: first-time consumption, by version", (s) => (
    <ol className="space-y-1.5 border-l-2 border-gray-200 pl-3">
      {s.versions.map((v) => <li key={v.version}><span className="font-semibold">{v.version}:</span> {v.first_time_consumption}</li>)}
    </ol>
  )],
  ["Release / bail and forum", (s) => s.bail_note],
  ["Vehicle and premises confiscation", (s) => s.confiscation],
  ["Sources", (s) => <SourceLinks sources={s.sources} />],
];

export function ComparisonMatrix({ data }) {
  const codes = Object.keys(data.states);
  return (
    <div className="overflow-x-auto">
      <table className="w-full table-fixed break-words text-left text-xs sm:min-w-[640px] sm:text-sm">
        <caption className="sr-only">Comparison of {codes.map((c) => data.states[c].state).join(" and ")} liquor law</caption>
        <colgroup><col className="w-24 sm:w-44" />{codes.map((c) => <col key={c} />)}</colgroup>
        <thead>
          <tr>
            <td />
            {codes.map((c) => (
              <th key={c} scope="col" className={`border-t-4 ${STATE_STYLE[c]?.border || "border-t-navy"} bg-white px-2 pb-3 pt-3 align-top sm:px-4`}>
                <span className="block font-serif text-lg font-semibold">{data.states[c].state}</span>
                <span className={`mt-1 inline-block rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${STATE_STYLE[c]?.badge || ""}`}>
                  {STATE_STYLE[c]?.tag}
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {ROWS.map(([label, render]) => (
            <tr key={label} className="border-t border-gray-100 align-top">
              <th scope="row" className="py-3 pr-2 text-[11px] font-semibold sm:pr-4 sm:text-xs uppercase tracking-wide text-slate-500">{label}</th>
              {codes.map((c) => <td key={c} className="px-2 py-3 leading-relaxed sm:px-4">{render(data.states[c])}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Checklist({ items }) {
  return (
    <ul className="mt-3 space-y-2 text-sm">
      {items.map((d) => (
        <li key={d} className="flex gap-2"><Icon name="check" className="mt-0.5 h-4 w-4 text-verified" /><span>{d}</span></li>
      ))}
    </ul>
  );
}

function DraftingImpact() {
  const [dir, setDir] = useState(DIRECTIONS[0]);
  const [impact, setImpact] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    let live = true;
    setLoading(true); setError(null);
    api.liquorImpact(dir.from, dir.to)
      .then((d) => live && setImpact(d))
      .catch((e) => live && setError(e.message))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [dir]);

  const fromGemini = Boolean(impact?.model);
  return (
    <section className="card p-5" aria-labelledby="impact">
      <h2 id="impact" className="font-serif text-lg font-semibold">What to change when the draft moves state</h2>
      <div role="group" aria-label="Direction of the draft" className="mt-3 inline-flex rounded-lg bg-slate-100 p-1">
        {DIRECTIONS.map((d) => {
          const on = dir.from === d.from;
          return (
            <button key={d.from} aria-pressed={on} disabled={loading} onClick={() => setDir(d)}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium disabled:opacity-60 ${on ? "bg-navy text-white shadow-sm" : "text-slate-700 hover:bg-white"}`}>
              <span className="sr-only">Moving a draft from </span>{d.fromName}
              <Icon name="arrowRight" className="h-4 w-4" /><span className="sr-only">to</span>{d.toName}
            </button>
          );
        })}
      </div>
      {loading && <p role="status" className="mt-3 text-sm text-slate-600">Preparing the drafting note for {dir.fromName} to {dir.toName}…</p>}
      {error && <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-repealed">Could not load the drafting note: {error}</p>}
      {impact && !loading && (
        <div aria-live="polite">
          {fromGemini
            ? <Markdown text={impact.summary} className="mt-3" />
            : <Checklist items={impact.checklist || []} />}
          <p className="mt-3 flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded bg-blue-50 px-2 py-0.5 font-mono text-[11px] font-medium text-blue-900 ring-1 ring-blue-200">
              {fromGemini ? `Gemini · ${impact.model}` : "Curated drafting checklist"}
            </span>
            <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-700">grounded on {impact.grounded_on}</span>
            {impact.cached && <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-700">cached</span>}
          </p>
          {fromGemini && impact.checklist?.length > 0 && (
            <details className="mt-3 text-sm">
              <summary className="cursor-pointer font-medium text-slate-700">Curated checklist for this direction</summary>
              <Checklist items={impact.checklist} />
            </details>
          )}
        </div>
      )}
    </section>
  );
}

export default function ComparatorView() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.liquor().then(setData).catch((e) => setError(e.message)); }, []);

  if (error) return <p role="alert" className="text-repealed">{error}</p>;
  if (!data) return <p role="status" className="text-slate-500">Loading…</p>;

  return (
    <div className="space-y-6">
      <section className="card p-5">
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Jurisdiction Comparator</p>
        <h2 className="font-serif text-2xl font-semibold">Same conduct, different states: {data.offence}</h2>
        <p className="mt-1 text-sm text-slate-600">
          As of <span className="font-mono">{data.as_of}</span>. State laws change too, so each amendment version is tracked. {data.data_note}
        </p>
        <div className="mt-4"><ComparisonMatrix data={data} /></div>
      </section>
      <DraftingImpact />
    </div>
  );
}
