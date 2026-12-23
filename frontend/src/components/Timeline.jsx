import Icon from "./Icon.jsx";

const fmtDay = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

// Everything recorded about one section, oldest first, from both ways a law changes: legislation and precedent.
// The pillar is shown by icon and text, never by colour alone.
export default function Timeline({ events }) {
  if (!events?.length) return null;
  return (
    <section className="mt-4" aria-labelledby="history">
      <h4 id="history" className="font-serif text-base font-semibold">Section history</h4>
      <ol className="mt-2 space-y-4 border-l-2 border-gray-200 pl-5">
        {events.map((e) => {
          const court = e.pillar === "Precedent";
          return (
            <li key={`${e.date}-${e.type}-${e.instrument}`} className="relative text-sm">
              <span className={`absolute -left-[31px] top-0 flex h-5 w-5 items-center justify-center rounded-full ${court ? "bg-navy text-white" : "bg-white text-navy ring-1 ring-navy"}`}>
                <Icon name={court ? "scale" : "edit"} className="h-3 w-3" />
              </span>
              <p className="text-xs text-slate-500">
                <time dateTime={e.date} className="font-mono">{fmtDay(e.date)}</time>
                {e.end_date && <> to <time dateTime={e.end_date} className="font-mono">{fmtDay(e.end_date)}</time></>}
                {" · "}{e.pillar}{e.state && <> · <span className="font-semibold text-navy">{e.state} only</span></>}
              </p>
              <p className="font-semibold">{e.provision}: {e.type.toLowerCase()}{e.successor && <> by {e.successor}</>}</p>
              <p className="text-slate-700">{e.what}</p>
              <p className="mt-0.5 text-xs text-slate-600">
                {court ? <><span className="font-serif italic">{e.instrument}</span>{e.court && `, ${e.court}`}</> : e.instrument}
                {e.source_url && (
                  <a href={e.source_url} target="_blank" rel="noopener noreferrer" className="ml-2 inline-flex items-center gap-1 font-medium text-blue-700 underline-offset-2 hover:underline">
                    Source<Icon name="external" className="h-3 w-3" /><span className="sr-only">for {e.provision}, {e.type} (opens in a new tab)</span>
                  </a>
                )}
              </p>
              {(e.contested || !e.verified) && (
                <p className="mt-0.5 text-xs font-medium text-review">
                  {[e.contested && "Not settled", !e.verified && "Awaiting lawyer sign-off"].filter(Boolean).join(" · ")}
                </p>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
