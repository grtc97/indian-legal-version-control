import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { fmtLong } from "../dates.js";
import Icon from "./Icon.jsx";

const STATES = {
  waiting: ["Awaiting sign-off", "clock", "text-review"],
  changes: ["Change requested", "edit", "text-repealed"],
  lapsed: ["Record changed: sign again", "alert", "text-review"],
  signed: ["Signed off", "shield", "text-verified"],
};
const TODO = ["waiting", "lapsed"];
const FILTERS = [["todo", "To review"], ["changes", "Change requested"], ["signed", "Signed off"], ["all", "All"]];
const inFilter = (r, f) => f === "all" || (f === "todo" ? TODO.includes(r.state) : r.state === f);
const PAGE = 30;

function Field({ label, children }) {
  if (!children) return null;
  return <div><dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt><dd className="mt-0.5">{children}</dd></div>;
}

function RecordDetail({ record, user, onDecide }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const j = record.judgment;
  const canSign = user.role === "lawyer";

  async function decide(decision) {
    setBusy(true); setError(null);
    try { await onDecide(record, decision, note); setNote(""); } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4 border-t border-gray-200 p-4 text-sm">
      {(record.before || record.after) && (
        <div className="grid gap-3 md:grid-cols-2">
          <Box label={record.kind === "law" && record.to ? `Old: ${record.heading}` : "Before"} text={record.before} />
          <Box label={record.to ? `New: ${record.to}` : "After"} text={record.after} />
        </div>
      )}
      <dl className="grid gap-3 sm:grid-cols-2">
        <Field label={record.kind === "treatment" ? "What the later court decided" : "Key change"}>{record.change}</Field>
        <Field label={record.kind === "treatment" ? "Decided on" : "Effective or decided on"}>
          {fmtLong(record.date)}{record.end_date && ` to ${fmtLong(record.end_date)}`}
        </Field>
        <Field label="Category">{[record.category, record.penalty_change && `penalty ${record.penalty_change}`].filter(Boolean).join(", ")}</Field>
        <Field label="Applies to">{record.applies_to}</Field>
        <Field label="State">{record.state_only && `${record.state_only} only`}</Field>
        <Field label="Settled?">{record.contested && "No: courts differ"}</Field>
      </dl>
      {j && (
        <div className="rounded-lg bg-slate-50 p-3 ring-1 ring-gray-200">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Judgment behind it (signed off together)</p>
          <p className="mt-1 font-serif text-base font-semibold italic">{j.case_title}</p>
          <p className="text-slate-600">{[j.court, j.citation || j.case_number, j.bench, j.decision_date && fmtLong(j.decision_date)].filter(Boolean).join(" · ")}</p>
          <p className="mt-1">{j.holding_summary}</p>
          {j.source_url && <a href={j.source_url} target="_blank" rel="noopener noreferrer" className="text-xs font-medium text-blue-700 hover:underline">Read the judgment<span className="sr-only"> (opens in a new tab)</span></a>}
        </div>
      )}
      <p>
        Source: {record.source}{" "}
        {record.source_url && <a href={record.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-medium text-blue-700 hover:underline">Open source<Icon name="external" className="h-3 w-3" /><span className="sr-only">(opens in a new tab)</span></a>}
      </p>
      {record.note && <p className="rounded-lg bg-amber-50 p-3 ring-1 ring-amber-200"><span className="font-semibold">{record.by}:</span> {record.note}</p>}
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-repealed">{error}</p>}
      {!canSign && <p className="text-slate-600">Only a lawyer&apos;s account can sign records off.</p>}
      {canSign && record.state === "signed" && record.by && (
        <button disabled={busy} onClick={() => decide("withdrawn")} className="rounded-md px-3 py-1.5 font-medium ring-1 ring-gray-300 hover:bg-slate-50">Withdraw sign-off</button>
      )}
      {canSign && record.state !== "signed" && (
        <div className="space-y-3">
          <label className="block font-medium">Note (needed when you ask for a change)
            <textarea rows={2} className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 font-normal" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} />
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <button disabled={busy} onClick={() => decide("approved")} className="inline-flex items-center gap-1.5 rounded-lg bg-verified px-4 py-2 font-medium text-white disabled:opacity-50"><Icon name="shield" />Sign off as {user.name}</button>
            <button disabled={busy || !note.trim()} onClick={() => decide("changes")} className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 font-medium ring-1 ring-gray-300 hover:bg-slate-50 disabled:opacity-50"><Icon name="edit" />Ask for a change</button>
          </div>
          <p className="text-xs text-slate-600">Signing off records your name and today&apos;s date, and means you have checked this record against its source.</p>
        </div>
      )}
    </div>
  );
}

function Box({ label, text }) {
  return (
    <div className="rounded-lg border border-gray-200 bg-white p-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 font-serif text-[15px] leading-relaxed">{text || "Not recorded"}</p>
    </div>
  );
}

function RecordRow({ record, open, onToggle, user, onDecide }) {
  const [label, icon, tone] = STATES[record.state];
  return (
    <li id={`record-${record.id}`} className="card scroll-mt-24 overflow-hidden">
      <h3>
        <button onClick={onToggle} aria-expanded={open} className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 p-4 text-left hover:bg-slate-50">
          <span className="font-mono text-sm font-semibold">{record.heading}</span>
          <span className="text-sm">{record.event}{record.to && <> {record.kind === "treatment" || record.event === "Replaced" ? "by" : "to"} <span className={record.kind === "treatment" ? "font-serif italic" : "font-mono"}>{record.to}</span></>}</span>
          <span className="min-w-40 flex-1 truncate text-sm text-slate-600">{record.title}</span>
          {record.priority === 1 && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium">Check first</span>}
          <span className={`inline-flex items-center gap-1 text-xs font-semibold ${tone}`}>
            <Icon name={icon} className="h-3.5 w-3.5" />{label}{record.by && record.on && ` · ${record.by}, ${fmtLong(record.on)}`}
          </span>
        </button>
      </h3>
      {open && <RecordDetail record={record} user={user} onDecide={onDecide} />}
    </li>
  );
}

// Every law and judgment record, riskiest first. Only a lawyer's account can sign one off.
export default function ReviewView({ user }) {
  const [records, setRecords] = useState(null);
  const [error, setError] = useState(null);
  const [filter, setFilter] = useState("todo");
  const [act, setAct] = useState("");
  const [search, setSearch] = useState("");
  const [openId, setOpenId] = useState(null);
  const [shown, setShown] = useState(PAGE);
  const [message, setMessage] = useState("");

  const load = () => api.review().then((d) => setRecords(d.records)).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);

  const acts = useMemo(() => [...new Set((records || []).map((r) => r.act))].sort(), [records]);
  const base = useMemo(() => {
    const words = search.trim().toLowerCase();
    return (records || []).filter((r) => (!act || r.act === act)
      && (!words || `${r.heading} ${r.to || ""} ${r.title}`.toLowerCase().includes(words)));
  }, [records, act, search]);
  const list = base.filter((r) => inFilter(r, filter));

  async function decide(record, decision, note) {
    let next;
    try {
      next = await api.decide(record.id, { decision, note, fingerprint: record.fingerprint });
    } catch (e) {
      if (e.status === 409) load(); // someone changed the record: show the current one
      throw e;
    }
    const following = list[list.findIndex((r) => r.id === record.id) + 1];
    setRecords((all) => all.map((r) => (r.id === next.id ? next : r)));
    setMessage(`${record.heading}: ${STATES[next.state][0].toLowerCase()}.`);
    if (decision !== "withdrawn" && following) {
      setOpenId(following.id);
      requestAnimationFrame(() => document.querySelector(`#record-${CSS.escape(following.id)} button`)?.focus());
    }
  }

  if (error) return <p role="alert" className="rounded-lg bg-red-50 p-3 text-repealed">{error}</p>;
  if (!records) return <p role="status" className="text-sm text-slate-500">Loading records…</p>;
  const signed = records.filter((r) => r.state === "signed").length;
  return (
    <div className="space-y-4">
      <section>
        <h2 className="font-serif text-2xl font-semibold">Review law records</h2>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Compare each record with its source, then sign it off or ask for a change. Court rulings and state changes come first: until they
          are signed off, LexDiff marks them Needs review. If a record is edited later, its sign-off lapses.
        </p>
        <p className="mt-2 font-semibold"><span className="font-mono">{signed}</span> of <span className="font-mono">{records.length}</span> signed off</p>
      </section>
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Filter records" className="flex flex-wrap gap-1.5">
          {FILTERS.map(([id, label]) => (
            <button key={id} onClick={() => { setFilter(id); setShown(PAGE); setOpenId(null); }} aria-pressed={filter === id}
              className={`rounded-full px-3 py-1.5 text-sm font-medium ring-1 ${filter === id ? "bg-navy text-white ring-navy" : "bg-white ring-gray-300 hover:bg-slate-50"}`}>
              {label} <span className="font-mono">{base.filter((r) => inFilter(r, id)).length}</span>
            </button>
          ))}
        </div>
        <select aria-label="Act" value={act} onChange={(e) => { setAct(e.target.value); setShown(PAGE); }} className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm">
          <option value="">All Acts</option>{acts.map((a) => <option key={a}>{a}</option>)}
        </select>
        <input type="search" aria-label="Search records" placeholder="Search section or title" value={search} onChange={(e) => { setSearch(e.target.value); setShown(PAGE); }}
          className="min-w-48 flex-1 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm sm:max-w-xs" />
      </div>
      <p role="status" className="sr-only">{message}</p>
      {list.length === 0 && <p className="card p-6 text-center text-sm text-slate-600">No records here.</p>}
      <ul className="space-y-2">
        {list.slice(0, shown).map((r) => (
          <RecordRow key={r.id} record={r} open={openId === r.id} onToggle={() => setOpenId(openId === r.id ? null : r.id)} user={user} onDecide={decide} />
        ))}
      </ul>
      {list.length > shown && <button onClick={() => setShown(shown + PAGE)} className="rounded-lg px-4 py-2 text-sm font-medium ring-1 ring-gray-300 hover:bg-white">Show more ({list.length - shown} left)</button>}
    </div>
  );
}
