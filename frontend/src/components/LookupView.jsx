import { useState } from "react";
import { api } from "../api.js";
import { fmtLong, STATES } from "../dates.js";
import { AuthorityCard } from "./AuthorityChecks.jsx";
import Icon from "./Icon.jsx";
import Timeline from "./Timeline.jsx";

const ACTS = ["IPC", "CrPC", "IEA", "BNS", "BNSS", "BSA", "IT Act", "Constitution"];
const FIELD = "mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-base";
const BUTTON = "inline-flex items-center gap-1.5 rounded-lg bg-navy px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50";
const TONE = { "In force": ["check", "bg-emerald-50 text-verified ring-emerald-200"], "Struck down": ["ban", "bg-red-50 text-repealed ring-red-200"] };

function useSearch(fetcher) {
  const [state, setState] = useState({ loading: false, data: null, error: null });
  const run = async (...args) => {
    setState({ loading: true, data: null, error: null });
    try { setState({ loading: false, data: await fetcher(...args), error: null }); }
    catch (e) { setState({ loading: false, data: null, error: e.message }); }
  };
  return [state, run];
}

function Provision({ label, provision }) {
  return (
    <section className="rounded-lg border border-gray-200 bg-white p-4">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      <h4 className="mt-1 font-mono text-sm font-semibold">{provision.act} {provision.section}</h4>
      <p className="mt-2 font-serif text-[15px] leading-relaxed">{provision.text || "LexDiff has no text for this date."}</p>
    </section>
  );
}

function DateAnswer({ answer, onPick }) {
  const { asked } = answer;
  if (!answer.found) {
    return (
      <div className="mt-4 rounded-lg bg-amber-50 p-4 text-sm text-amber-950 ring-1 ring-amber-200">
        <p>{asked.act} {asked.section} is not in LexDiff&apos;s records, so there is no answer to give. Check the official text.</p>
        {answer.suggestions.length > 0 && (
          <p className="mt-2 flex flex-wrap items-center gap-2">Recorded parts of this section:
            {answer.suggestions.map((s) => (
              <button key={s} type="button" onClick={() => onPick(s)} className="rounded bg-white px-2 py-1 font-mono text-xs text-blue-700 ring-1 ring-amber-200 hover:underline">{s}</button>
            ))}
          </p>
        )}
      </div>
    );
  }
  const [icon, tone] = TONE[answer.status] || ["alert", "bg-amber-50 text-review ring-amber-200"];
  return (
    <div className="mt-5 space-y-3">
      <p className="flex flex-wrap items-center gap-2">
        <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ${tone}`}><Icon name={icon} className="h-3.5 w-3.5" />{answer.status}</span>
        <span className="font-semibold">{answer.headline}</span>
      </p>
      <p className="text-sm text-slate-600">{answer.title}</p>
      <div className={`grid gap-3 ${answer.instead ? "md:grid-cols-2" : ""}`}>
        {answer.instead && <Provision label={`In force on ${fmtLong(asked.date)}`} provision={answer.instead} />}
        {answer.text && <Provision label={answer.instead ? "The section you asked about" : "What it said"} provision={{ ...asked, text: answer.text }} />}
      </div>
      {answer.notes.length > 0 && (
        <ul className="space-y-1.5 rounded-lg bg-amber-50 p-4 text-sm text-amber-950 ring-1 ring-amber-200">
          {answer.notes.map((n) => <li key={n} className="flex gap-2"><Icon name="info" className="mt-0.5 h-4 w-4 text-review" /><span>{n}</span></li>)}
        </ul>
      )}
      <p className="text-xs text-slate-600">
        Source: {answer.source}
        {answer.source_url && <> · <a href={answer.source_url} target="_blank" rel="noopener noreferrer" className="font-medium text-blue-700 hover:underline">Official source<span className="sr-only"> (opens in a new tab)</span></a></>}
      </p>
      <Timeline events={answer.timeline} />
    </div>
  );
}

function AskByDate() {
  const [form, setForm] = useState({ act: "IPC", section: "", day: "", state: "" });
  const [{ loading, data, error }, ask] = useSearch(api.onDate);
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const pick = (section) => { const next = { ...form, section }; setForm(next); ask(next); };
  return (
    <section className="card p-5" aria-labelledby="ask-date">
      <h2 id="ask-date" className="font-serif text-2xl font-semibold">What did a section say on a date?</h2>
      <p className="mt-1 text-sm text-slate-600">From LexDiff&apos;s law records. No document needed.</p>
      <form onSubmit={(e) => { e.preventDefault(); ask(form); }} className="mt-4 grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <label className="text-sm font-medium">Act
          <input className={FIELD} list="acts" value={form.act} onChange={set("act")} required maxLength={120} />
          <datalist id="acts">{ACTS.map((a) => <option key={a} value={a} />)}</datalist>
        </label>
        <label className="text-sm font-medium">Section
          <input className={FIELD} value={form.section} onChange={set("section")} placeholder="e.g. 420" required maxLength={80} />
        </label>
        <label className="text-sm font-medium">Date
          <input className={FIELD} type="date" value={form.day} onChange={set("day")} required min="1800-01-01" max="2100-12-31" />
        </label>
        <label className="text-sm font-medium">State (optional)
          <select className={FIELD} value={form.state} onChange={set("state")}>
            <option value="">All India</option>{STATES.map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <button disabled={loading} className={`${BUTTON} justify-center`}><Icon name="calendar" />{loading ? "Looking…" : "Look up"}</button>
      </form>
      <div aria-live="polite">
        {error && <p className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-repealed">{error}</p>}
        {data && <DateAnswer answer={data} onPick={pick} />}
      </div>
    </section>
  );
}

function CheckJudgment() {
  const [query, setQuery] = useState("");
  const [{ loading, data, error }, check] = useSearch(api.authorities);
  return (
    <section className="card p-5" aria-labelledby="ask-case">
      <h2 id="ask-case" className="font-serif text-2xl font-semibold">Is this judgment still good law?</h2>
      <p className="mt-1 text-sm text-slate-600">Checks LexDiff&apos;s records of judgments that were overruled, stayed or changed by a later court.</p>
      <form onSubmit={(e) => { e.preventDefault(); check(query); }} className="mt-4 flex flex-wrap items-end gap-3">
        <label className="min-w-56 flex-1 text-sm font-medium">Case name or citation
          <input className={FIELD} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. Shafhi Mohammad or (2018) 2 SCC 801"
            required minLength={4} maxLength={300} />
        </label>
        <button disabled={loading} className={BUTTON}><Icon name="scale" />{loading ? "Checking…" : "Check"}</button>
      </form>
      <div aria-live="polite" className="mt-4">
        {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-repealed">{error}</p>}
        {data && (data.warnings.length > 0
          ? <ul className="space-y-3">{data.warnings.map((c) => <AuthorityCard key={c.id} check={c} />)}</ul>
          : (
            <p className="rounded-lg bg-amber-50 p-4 text-sm text-amber-950 ring-1 ring-amber-200">
              Not in LexDiff&apos;s records. That does not mean it is good law: LexDiff knows only {data.records} such judgments. Check a citator.
            </p>
          ))}
      </div>
    </section>
  );
}

export default function LookupView() {
  return <div className="space-y-6"><AskByDate /><CheckJudgment /></div>;
}
