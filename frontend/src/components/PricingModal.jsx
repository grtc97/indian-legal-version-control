import { useEffect, useRef, useState } from "react";
import Icon from "./Icon.jsx";

// Plans shown for the product's commercial model. No payment, no login: early access is by request.
const PLANS = [
  {
    name: "Solo Advocate",
    price: "Free",
    sub: "then ₹999 / month for Pro",
    points: ["Free: up to 5 case audits a month, Law Diff, Jurisdiction Comparator",
      "Pro: unlimited Case File Updater scans, Precedent Impact alerts, .docx redline reports"],
  },
  {
    name: "Chambers & Law Firms",
    price: "₹4,999",
    sub: "per month, up to 10 advocates",
    featured: true,
    points: ["Everything in Pro", "Shared matter workspaces", "Microsoft Word add-in (coming soon)", "Priority support"],
  },
  {
    name: "Enterprise & Senior Counsel",
    price: "Custom",
    sub: "annual agreement",
    points: ["Private on-premise deployment with Gemma (roadmap)", "Custom state and tribunal rule sets", "SSO and audit logs"],
  },
];

// Accessible dialog: focus moves in, Esc / backdrop / close button close it, focus returns to the trigger.
export default function PricingModal({ open, onClose, onStartFree }) {
  const closeRef = useRef(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const [requested, setRequested] = useState(false);

  useEffect(() => {
    if (!open) return undefined;
    setRequested(false);
    const trigger = document.activeElement;
    closeRef.current?.focus();
    const onKey = (e) => e.key === "Escape" && onCloseRef.current();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (trigger instanceof HTMLElement) trigger.focus();
    };
  }, [open]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" onClick={onClose}>
      <section role="dialog" aria-modal="true" aria-labelledby="pricing-title" onClick={(e) => e.stopPropagation()}
        className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-2xl bg-canvas p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Plans &amp; Pricing</p>
            <h2 id="pricing-title" className="font-serif text-2xl font-semibold">Simple plans for advocates and firms</h2>
            <p className="mt-1 text-sm text-slate-600">Prices in INR, exclusive of GST. Cancel any time.</p>
          </div>
          <button ref={closeRef} onClick={onClose} aria-label="Close" className="rounded-lg p-2 text-slate-600 ring-1 ring-gray-200 hover:bg-white">
            <Icon name="x" className="h-5 w-5" />
          </button>
        </div>
        <ul className="mt-5 grid gap-4 md:grid-cols-3">
          {PLANS.map((p) => (
            <li key={p.name} className={`card flex flex-col p-5 ${p.featured ? "ring-2 ring-navy" : ""}`}>
              {p.featured && <span className="mb-2 self-start rounded-full bg-navy px-2 py-0.5 text-[11px] font-semibold text-white">Most popular</span>}
              <h3 className="font-serif text-lg font-semibold">{p.name}</h3>
              <p className="mt-2 font-serif text-3xl font-semibold">{p.price}</p>
              <p className="text-xs text-slate-500">{p.sub}</p>
              <ul className="mt-4 flex-1 space-y-2 text-sm">
                {p.points.map((pt) => (
                  <li key={pt} className="flex gap-2"><Icon name="check" className="mt-0.5 h-4 w-4 text-verified" /><span>{pt}</span></li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
        <div className="mt-5 flex flex-wrap items-center gap-3">
          <button onClick={onStartFree} className="inline-flex items-center gap-1.5 rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-slate-700">
            Start free: no sign-up<Icon name="arrowRight" />
          </button>
          <button onClick={() => setRequested(true)} className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-medium ring-1 ring-gray-300 hover:bg-white">
            <Icon name="briefcase" />Request early access for your firm
          </button>
          {requested && (
            <p role="status" className="text-sm text-slate-700">
              Early access is opening soon for a first group of chambers and firms. Ask for a walkthrough at the demo.
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
