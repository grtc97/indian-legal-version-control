import { fmtLong } from "../dates.js";
import Icon from "./Icon.jsx";

// One judgment that a later court has overruled, stayed or changed.
export function AuthorityCard({ check }) {
  return (
    <li className="rounded-lg border border-red-200 bg-white p-4 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 text-xs font-semibold text-repealed ring-1 ring-red-200">
          <Icon name="ban" className="h-3.5 w-3.5" />{check.effect}
        </span>
        <span className="font-serif text-base font-semibold italic">{check.case_title}</span>
        {check.citation && <span className="font-mono text-xs text-slate-600">{check.citation}</span>}
      </p>
      <p className="mt-2">{check.point}</p>
      <p className="mt-1 text-slate-700">
        By <span className="font-serif italic">{check.by_title}</span>{check.by_citation && `, ${check.by_citation}`} ({fmtLong(check.by_date)}).{" "}
        {check.weight}
      </p>
      {check.name_only && <p className="mt-1 text-xs font-medium text-review">Matched by name only. Compare the citation: it may be a different case.</p>}
      {check.later_case_cited && <p className="mt-1 text-xs text-slate-600">Your document also cites the later ruling, so it may already deal with this.</p>}
      {check.decided_after_document && <p className="mt-1 text-xs text-slate-600">Decided after this document was drafted.</p>}
      <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        {check.source_url && (
          <a href={check.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-medium text-blue-700 underline-offset-2 hover:underline">
            {check.source_is_quote ? "Read a later judgment that quotes it" : "Read the judgment"}<Icon name="external" className="h-3 w-3" /><span className="sr-only">(opens in a new tab)</span>
          </a>
        )}
        {!check.verified && <span className="font-medium text-review">Awaiting lawyer sign-off: check it before you rely on it.</span>}
      </p>
    </li>
  );
}

// Shown with a scan. Silence would read as "good law", so the citations that could not be checked are always listed.
export default function AuthorityChecks({ report }) {
  if (!report || (!report.warnings.length && !report.unchecked.length)) return null;
  return (
    <section className="card p-5" aria-labelledby="goodlaw">
      <h2 id="goodlaw" className="font-serif text-lg font-semibold">Are the cited judgments still good law?</h2>
      {report.warnings.length > 0 ? (
        <ul className="mt-3 space-y-3">{report.warnings.map((c) => <AuthorityCard key={c.id} check={c} />)}</ul>
      ) : (
        <p className="mt-1 text-sm text-slate-700">None of the {report.records} overruled, stayed or changed judgments LexDiff knows is cited here.</p>
      )}
      {report.unchecked.length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer font-medium">
            {report.unchecked.length} citation{report.unchecked.length > 1 ? "s" : ""} LexDiff has no record of: check {report.unchecked.length > 1 ? "them" : "it"} yourself
          </summary>
          <p className="mt-2 break-words font-mono text-xs leading-relaxed text-slate-700">{report.unchecked.join(" · ")}</p>
        </details>
      )}
    </section>
  );
}
