import Icon from "./Icon.jsx";

// Status is shown with an icon AND text, never colour alone (accessibility).
// Semantic palette: emerald = fine, indigo/sky = changes, crimson = repealed, purple = old law, amber = review.
export const STATUS_STYLES = {
  "Valid": { icon: "check", cls: "bg-emerald-50 text-verified ring-emerald-300" },
  "Renumbered": { icon: "swap", cls: "bg-sky-50 text-sky-800 ring-sky-300" },
  "Changed": { icon: "edit", cls: "bg-indigo-50 text-indigo-800 ring-indigo-300" },
  "Repealed / no equivalent": { icon: "ban", cls: "bg-red-50 text-repealed ring-red-300" },
  "Struck down": { icon: "x", cls: "bg-repealed text-white ring-repealed" },
  "Not in force": { icon: "alert", cls: "bg-red-50 text-repealed ring-red-300" },
  "Old law still applies": { icon: "clock", cls: "bg-violet-50 text-oldlaw ring-violet-300" },
  "Needs review": { icon: "scale", cls: "bg-amber-50 text-review ring-amber-300" },
};

// Second label: what a court did to the section, shown beside the main status.
export function CourtChip({ label }) {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-full bg-white px-2.5 py-0.5 text-xs font-semibold text-navy ring-1 ring-navy">
      <Icon name="scale" className="h-3.5 w-3.5" />
      Court: {label.toLowerCase()}
    </span>
  );
}

export default function StatusChip({ status }) {
  const s = STATUS_STYLES[status] || { icon: "help", cls: "bg-slate-100 text-slate-800 ring-slate-300" };
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ${s.cls}`}>
      <Icon name={s.icon} className="h-3.5 w-3.5" />
      {status}
    </span>
  );
}
