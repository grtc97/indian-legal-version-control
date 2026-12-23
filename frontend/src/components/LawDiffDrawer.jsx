import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import Icon from "./Icon.jsx";
import Markdown from "./Markdown.jsx";
import Timeline from "./Timeline.jsx";

function ProvisionCard({ tone, label, provision, empty }) {
  const styles = tone === "old" ? "border-red-200 bg-red-50/60" : "border-emerald-200 bg-emerald-50/60";
  return (
    <section className={`rounded-lg border p-4 ${styles}`}>
      <p className={`text-[11px] font-semibold uppercase tracking-wide ${tone === "old" ? "text-repealed" : "text-verified"}`}>{label}</p>
      <h4 className="mt-1 font-mono text-sm font-semibold">
        {provision.act ? `${provision.act} ${provision.section}` : empty}
      </h4>
      <p className="mt-2 font-serif text-[15px] leading-relaxed text-slate-800">{provision.summary}</p>
    </section>
  );
}

// Old vs new provision + plain-English explanation for one citation. Used inline (desktop inspector)
// and inside the slide-over drawer (small screens).
export function LawDiffPanel({ citation }) {
  const [diff, setDiff] = useState(null);
  const [explanation, setExplanation] = useState(null);
  const [error, setError] = useState(null);
  const [explainError, setExplainError] = useState(null);

  useEffect(() => {
    if (!citation) return undefined;
    let live = true; // ignore responses for a citation the user has already left
    setDiff(null); setExplanation(null); setError(null); setExplainError(null);
    api.law(citation.act, citation.section, citation.state)
      .then((d) => live && setDiff(d))
      .catch((e) => live && setError(e.message));
    api.explain(citation.act, citation.section)
      .then((d) => live && setExplanation(d))
      .catch((e) => live && setExplainError(e.message));
    return () => { live = false; };
  }, [citation]);

  if (!citation) {
    return <p className="text-sm text-slate-500">Select a citation to see what changed between the old and new law.</p>;
  }
  const fromGemini = explanation?.model && explanation.model !== "curated data";
  return (
    <div aria-live="polite">
      {citation.context && (
        <figure className="mb-4 rounded-lg bg-slate-50 p-3 ring-1 ring-gray-200">
          <figcaption className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Cited in your document</figcaption>
          <blockquote className="mt-1 border-l-2 border-navy pl-3 font-serif text-[15px] leading-relaxed text-slate-800">{citation.context}</blockquote>
        </figure>
      )}
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-repealed">{error}</p>}
      {!diff && !error && <p role="status" className="text-sm text-slate-500">Loading…</p>}
      {diff && (
        <>
          <div className="grid gap-3">
            <ProvisionCard tone="old" label={diff.new ? "Old law" : "The section"} provision={diff.old} />
            {diff.new && (
              <ProvisionCard tone="new" label={`New law · in force from ${diff.effective_from}`} provision={diff.new}
                empty="No corresponding provision" />
            )}
          </div>
          <div className="mt-3 flex gap-3 rounded-lg bg-amber-50 p-4 text-sm ring-1 ring-amber-200">
            <Icon name="alert" className="mt-0.5 h-5 w-5 text-review" />
            <div>
              <p className="font-semibold text-amber-950">Key change · {diff.change_category}</p>
              <p className="mt-1 text-amber-950">{diff.key_delta}</p>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600">
            <span>Source: {diff.source}</span>
            {diff.source_url && (
              <a href={diff.source_url} target="_blank" rel="noopener noreferrer"
                className="inline-flex items-center gap-1 font-medium text-blue-700 underline-offset-2 hover:underline">
                View official source<Icon name="external" className="h-3.5 w-3.5" />
                <span className="sr-only">(opens in a new tab)</span>
              </a>
            )}
            {diff.verified
              ? <span className="inline-flex items-center gap-1 font-semibold text-verified"><Icon name="shield" className="h-3.5 w-3.5" />Lawyer-verified</span>
              : <span className="inline-flex items-center gap-1"><Icon name="info" className="h-3.5 w-3.5" />Awaiting lawyer sign-off</span>}
          </div>
          <Timeline events={diff.timeline} />
        </>
      )}

      <section className="mt-5 rounded-lg border border-gray-200 bg-slate-50/60 p-4">
        <h4 className="font-serif text-base font-semibold">Plain-English analysis</h4>
        <p className="text-xs text-slate-500">Punishment, bail and procedure, explained from the provision text above.</p>
        {explanation && <Markdown text={explanation.explanation} className="mt-2" />}
        {!explanation && !explainError && <p role="status" className="mt-2 text-sm text-slate-500">Preparing the analysis…</p>}
        {explanation?.sign_in_for_ai && <p className="mt-2 text-xs text-slate-600">Sign in for the full Gemini explanation.</p>}
        {explainError && <p className="mt-2 text-sm text-repealed">Analysis unavailable: {explainError}</p>}
        {explanation?.model && (
          <p className="mt-3 inline-flex items-center gap-1 rounded bg-blue-50 px-2 py-0.5 font-mono text-[11px] font-medium text-blue-900 ring-1 ring-blue-200">
            {fromGemini ? `Gemini · ${explanation.model}${explanation.cached ? " · cached" : ""}` : "Summary from LexDiff's law data"}
          </p>
        )}
      </section>
    </div>
  );
}

// Slide-over dialog for small screens: focus moves in, Esc closes, focus returns to the trigger.
export default function LawDiffDrawer({ citation, onClose }) {
  const closeRef = useRef(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!citation) return undefined;
    const trigger = document.activeElement;
    closeRef.current?.focus();
    const onKey = (e) => e.key === "Escape" && onCloseRef.current();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (trigger instanceof HTMLElement) trigger.focus();
    };
  }, [citation]);

  if (!citation) return null;
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/40" onClick={onClose}>
      <aside role="dialog" aria-modal="true" aria-labelledby="drawer-title"
        className="h-full w-full max-w-2xl overflow-y-auto bg-white p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Law Diff</p>
            <h2 id="drawer-title" className="font-serif text-xl font-semibold">
              What changed: <span className="font-mono text-lg">{citation.act} {citation.section}</span>
            </h2>
          </div>
          <button ref={closeRef} onClick={onClose} aria-label="Close"
            className="rounded-lg p-2 text-slate-600 ring-1 ring-gray-200 hover:bg-slate-100">
            <Icon name="x" className="h-5 w-5" />
          </button>
        </div>
        <LawDiffPanel citation={citation} />
      </aside>
    </div>
  );
}
