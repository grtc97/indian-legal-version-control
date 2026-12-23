import { useEffect, useState } from "react";
import { api } from "../api.js";
import { fmtLong } from "../dates.js";
import Icon from "./Icon.jsx";

const DATES = [["offence_date", "Offence"], ["fir_date", "FIR"], ["filing_date", "Filed"]];

function WatchCard({ item, onRead, onDelete }) {
  const [confirming, setConfirming] = useState(false);
  const n = item.alerts.length;
  return (
    <li className={`card p-5 ${n ? "border-l-4 border-l-review" : ""}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="font-serif text-lg font-semibold">{item.label}</h3>
          <p className="mt-0.5 text-sm text-slate-600">
            {[item.state, ...DATES.filter(([k]) => item[k]).map(([k, l]) => `${l} ${fmtLong(item[k])}`)].filter(Boolean).join(" · ")}
          </p>
        </div>
        <p className={`inline-flex items-center gap-1 text-sm font-semibold ${n ? "text-review" : "text-verified"}`}>
          <Icon name={n ? "bell" : "check"} />{n ? `${n} change${n > 1 ? "s" : ""} to check` : "No changes"}
        </p>
      </div>
      {n > 0 && (
        <ul className="mt-3 space-y-2">
          {item.alerts.map((a) => (
            <li key={a.kind + a.title} className="rounded-lg bg-amber-50 p-3 text-sm ring-1 ring-amber-200">
              <p className="text-xs font-semibold text-review">{a.kind}{a.before && ` (was: ${a.before})`}</p>
              <p className="font-semibold">{a.title}</p>
              <p className="text-slate-700">{a.detail}</p>
              {a.source_url && <a href={a.source_url} target="_blank" rel="noopener noreferrer" className="text-xs font-medium text-blue-700 hover:underline">Source<span className="sr-only"> for {a.title} (opens in a new tab)</span></a>}
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 break-words font-mono text-xs text-slate-600">
        {[...item.sections.map((s) => `${s.act} ${s.section}`), ...item.judgments].join(" · ")}
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
        {n > 0 && <button onClick={() => onRead(item)} className="inline-flex items-center gap-1 rounded-md bg-navy px-3 py-1.5 font-medium text-white hover:bg-slate-700"><Icon name="check" />Mark as read</button>}
        {confirming ? (
          <>
            <button onClick={() => onDelete(item)} className="rounded-md bg-repealed px-3 py-1.5 font-medium text-white">Delete for good</button>
            <button onClick={() => setConfirming(false)} className="rounded-md px-3 py-1.5 font-medium ring-1 ring-gray-300">Keep</button>
          </>
        ) : <button onClick={() => setConfirming(true)} aria-label={`Stop watching ${item.label}`} className="rounded-md px-3 py-1.5 font-medium text-slate-700 ring-1 ring-gray-300 hover:bg-slate-50">Stop watching</button>}
        <span className="ml-auto text-xs text-slate-500">Saved {fmtLong(item.saved_on)} · last read {fmtLong(item.checked_on)}</span>
      </div>
    </li>
  );
}

export default function WatchView({ user, onSignIn, onAlerts, onScan }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState(null);

  const show = (list) => { setItems(list); onAlerts(list.filter((w) => w.alerts.length).length); };
  useEffect(() => {
    setItems(null); setError(null); // never show the previous person's cases
    if (!user) return undefined;
    let live = true;
    api.watches().then((d) => live && show(d.watches)).catch((e) => live && setError(e.message));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  async function act(fn) {
    setError(null);
    try { show(await fn()); } catch (e) { setError(e.message); }
  }
  const read = (w) => act(async () => { const next = await api.readWatch(w.id); return items.map((i) => (i.id === w.id ? next : i)); });
  const remove = (w) => act(async () => { await api.deleteWatch(w.id); return items.filter((i) => i.id !== w.id); });

  return (
    <div className="space-y-5">
      <section>
        <h2 className="font-serif text-2xl font-semibold">Case watch</h2>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          See which of your cases are affected when a law or judgment changes. LexDiff keeps only the label you type, the state, dates,
          citations and topic words. It never keeps the document. Alerts appear here when you open LexDiff; nothing is e-mailed.
        </p>
      </section>
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-repealed">{error}</p>}
      {!user && (
        <section className="card p-6 text-center">
          <p>Sign in to see the cases you watch.</p>
          <button onClick={() => onSignIn()} className="mt-3 rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-slate-700">Sign in</button>
        </section>
      )}
      {user && !items && !error && <p role="status" className="text-sm text-slate-500">Checking your cases…</p>}
      {user && items?.length === 0 && (
        <section className="card p-6 text-center">
          <p>You are not watching any case yet. Check a document, then choose “Watch this case” under the results.</p>
          <button onClick={onScan} className="mt-3 rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-slate-700">Check a document</button>
        </section>
      )}
      {user && items?.length > 0 && <ul className="space-y-4">{items.map((w) => <WatchCard key={w.id} item={w} onRead={read} onDelete={remove} />)}</ul>}
    </div>
  );
}

// Under a scan's results: save the citations and dates of this case.
export function WatchThisCase({ result, requireSignIn }) {
  const [open, setOpen] = useState(false);
  const [label, setLabel] = useState("");
  const [topics, setTopics] = useState("");
  const [status, setStatus] = useState(null); // "saving" | "saved" | {error}
  const { case: facts, assessments, authorities } = result;
  if (!assessments.length) return null;

  const save = () => requireSignIn("Sign in to watch this case.", async () => {
    setStatus("saving");
    try {
      await api.addWatch({
        label, topics, state: facts.state, offence_date: facts.offence_date, offence_end_date: facts.offence_end_date,
        fir_date: facts.fir_date, filing_date: facts.filing_date,
        sections: assessments.slice(0, 150).map((a) => ({
          act: a.act.slice(0, 120), section: a.section.slice(0, 80), offence_date: a.offence_date, offence_end_date: a.offence_end_date,
        })),
        judgments: [...authorities.warnings.map((w) => [w.case_title, w.citation].filter(Boolean).join(", ")), ...authorities.unchecked].slice(0, 60),
      });
      setStatus("saved");
    } catch (e) { setStatus({ error: e.message }); }
  });

  return (
    <section className="card p-5" aria-labelledby="watch">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="watch" className="font-serif text-lg font-semibold">Watch this case</h2>
          <p className="text-sm text-slate-600">Get an alert here when a law or judgment it cites changes. Only citations and dates are saved.</p>
        </div>
        {!open && <button onClick={() => setOpen(true)} className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-medium text-navy ring-1 ring-navy hover:bg-slate-50"><Icon name="bell" />Watch</button>}
      </div>
      {open && status !== "saved" && (
        <form onSubmit={(e) => { e.preventDefault(); save(); }} className="mt-3 grid items-end gap-3 sm:grid-cols-2">
          <label className="text-sm font-medium">Label (not the client&apos;s name)
            <input autoFocus className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. Bail matter 12/2026" required maxLength={80} />
          </label>
          <label className="text-sm font-medium">Topic words (optional)
            <input className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2" value={topics} onChange={(e) => setTopics(e.target.value)} placeholder="e.g. law school attendance" maxLength={200} />
          </label>
          <p className="text-xs text-slate-500">Topic words help match new judgments on the subject.</p>
          <button disabled={status === "saving"} className="justify-self-start rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50 sm:justify-self-end">
            {status === "saving" ? "Saving…" : "Save"}
          </button>
        </form>
      )}
      {status === "saved" && <p role="status" className="mt-3 flex items-center gap-1.5 text-sm font-medium text-verified"><Icon name="check" />Saved. You will find it under Case watch.</p>}
      {status?.error && <p role="alert" className="mt-3 text-sm text-repealed">Could not save: {status.error}</p>}
    </section>
  );
}
