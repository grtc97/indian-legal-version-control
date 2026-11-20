import Icon from "./Icon.jsx";

// Live Pipeline Trace: what actually ran for this result (model, tool calls, data source, latency).
const STATUS_STYLE = {
  ok: ["check", "ok", "bg-emerald-100 text-emerald-900"],
  fallback: ["retry", "fallback", "bg-amber-100 text-amber-900"],
  flagged: ["alert", "flagged", "bg-orange-100 text-orange-900"],
  failed: ["x", "failed", "bg-rose-100 text-rose-900"],
};

function StepStatus({ status }) {
  const [icon, label, cls] = STATUS_STYLE[status] || STATUS_STYLE.ok;
  return (
    <span className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-semibold ${cls}`}>
      <Icon name={icon} className="h-3.5 w-3.5" />{label}
    </span>
  );
}

const PILL = {
  ok: "bg-emerald-50 text-verified ring-emerald-200",
  fallback: "bg-amber-50 text-review ring-amber-200",
  flagged: "bg-amber-50 text-review ring-amber-200",
  failed: "bg-red-50 text-repealed ring-red-200",
};

// One pill per step, visible without expanding: status, model (or "rules") and latency.
function StepPills({ steps }) {
  return (
    <ol className="mt-2 flex flex-wrap items-center gap-1.5" aria-label="Pipeline steps">
      {steps.map((s, i) => (
        <li key={`${s.step}-${i}`} className="flex items-center gap-1.5">
          {i > 0 && <Icon name="arrowRight" className="h-3 w-3 text-slate-400" />}
          <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${PILL[s.status] || PILL.ok}`}>
            <Icon name={(STATUS_STYLE[s.status] || STATUS_STYLE.ok)[0]} className="h-3 w-3" />
            {s.step}
            <span className="font-mono text-[11px] opacity-80">{s.model || (s.step === "Cache" ? "cache" : "rules")} · {s.latency_ms} ms</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

export default function PipelineTrace({ steps = [], totalMs = 0, cached = false }) {
  if (!steps.length) return null;
  return (
    <details className="card p-5 text-sm">
      <summary className="cursor-pointer">
        <span className="font-serif text-base font-semibold">Inspect AI &amp; grounding trace</span>
        <span className="ml-2 font-mono text-xs text-slate-500">{steps.length} steps · {totalMs} ms{cached ? " · cached" : ""}</span>
        <StepPills steps={steps} />
      </summary>
      <p className="mt-3 text-xs text-slate-600">
        What actually ran for this document: the Gemini model that answered, every lookup_section tool call,
        where the law data came from, and the verifier result.
      </p>
      <ol className="mt-3 space-y-3">
        {steps.map((s, i) => (
          <li key={`${s.step}-${i}`} className="rounded-lg border border-gray-200 p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold">{i + 1}. {s.step}</span>
              <StepStatus status={s.status} />
              {s.model && <span className="rounded bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-900 ring-1 ring-blue-200">{s.model}</span>}
              {!s.model && s.step !== "Cache" && <span className="text-xs text-slate-500">deterministic</span>}
              {s.source && <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">data: {s.source}</span>}
              <span className="ml-auto text-xs tabular-nums text-slate-500">
                {s.tokens_in != null && `${s.tokens_in} in / ${s.tokens_out ?? 0} out tokens · `}{s.latency_ms} ms
              </span>
            </div>
            {s.detail && <p className="mt-1 text-slate-700">{s.detail}</p>}
            {s.tool_calls?.length > 0 && (
              <ul className="mt-2 space-y-0.5 font-mono text-xs text-slate-700" aria-label={`Tool calls in ${s.step}`}>
                {s.tool_calls.map((c, j) => (
                  <li key={j} className="flex items-center gap-1.5"><Icon name="tool" className="h-3 w-3 text-slate-500" />{c}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ol>
    </details>
  );
}
