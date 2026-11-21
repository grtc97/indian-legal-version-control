import { useEffect, useState } from "react";
import { api } from "./api.js";
import Icon from "./components/Icon.jsx";
import ScannerView from "./components/ScannerView.jsx";
import ComparatorView from "./components/ComparatorView.jsx";
import HowItWorks from "./components/HowItWorks.jsx";
import PrecedentView from "./components/PrecedentView.jsx";
import PricingModal from "./components/PricingModal.jsx";

// Primary navigation: the three product features. "How it works" and pricing are utility links.
const TABS = [
  ["scan", "Case File Updater"],
  ["compare", "Jurisdiction Comparator"],
  ["precedent", "Precedent Impact"],
];
const VIEWS = { scan: ScannerView, compare: ComparatorView, precedent: PrecedentView, how: HowItWorks };

// Small, honest system indicator for the footer, shown only once /api/health has answered.
function SystemIndicator() {
  const [health, setHealth] = useState(null);
  useEffect(() => { api.health().then(setHealth).catch(() => setHealth(false)); }, []);
  if (health === null) return null;
  if (health === false) return <span className="text-review">Service check failed</span>;
  const parts = [health.law_source === "bigquery" ? "BigQuery" : "Bundled law data", health.gemini_configured ? "Gemini live" : "Gemini off"];
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={`h-1.5 w-1.5 rounded-full ${health.gemini_configured ? "bg-verified" : "bg-review"}`} aria-hidden="true" />
      {parts.join(" · ")}
    </span>
  );
}

function Brand({ onHome }) {
  return (
    <button onClick={onHome} title="LexDiff home" aria-label="LexDiff home: start a new scan"
      className="group flex cursor-pointer items-center gap-3 rounded-lg text-left">
      <span className="flex h-11 w-11 items-center justify-center rounded-lg bg-navy text-white transition group-hover:bg-slate-700" aria-hidden="true">
        <Icon name="scale" className="h-6 w-6" />
      </span>
      <span className="leading-tight">
        <span className="block font-serif text-[1.8rem] font-semibold tracking-tight group-hover:underline group-hover:underline-offset-4">LexDiff</span>
        <span className="hidden text-[0.9rem] text-slate-600 sm:block">Version control for Indian law</span>
      </span>
    </button>
  );
}

function UtilityLink({ icon, label, onClick, active }) {
  return (
    <button onClick={onClick} aria-current={active ? "page" : undefined}
      className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-2 text-[1.05rem] ${active ? "font-medium text-navy" : "text-slate-600 hover:text-navy"}`}>
      <Icon name={icon} className="h-5 w-5" />{label}
    </button>
  );
}

function Footer({ onHow, onPricing }) {
  return (
    <footer className="border-t border-slate-200 bg-white/80">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 py-4 text-xs text-slate-500">
        <p className="max-w-md">
          <span className="font-serif text-sm font-semibold text-navy">LexDiff</span> · Version control for Indian law.
          Drafting assistance for legal professionals, not legal advice. Final review and filing responsibility remains with counsel.
        </p>
        <nav aria-label="Footer" className="flex gap-4">
          <button onClick={onHow} className="hover:text-navy">How it works</button>
          <button onClick={onPricing} className="hover:text-navy">Plans &amp; Pricing</button>
        </nav>
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>Hosted in Mumbai, India · Uploaded files are never stored</span>
          <SystemIndicator />
        </p>
      </div>
    </footer>
  );
}

export default function App() {
  const [view, setView] = useState("scan");
  const [scanKey, setScanKey] = useState(0);          // remounting the Case File Updater clears any result or drawer
  const [pricingOpen, setPricingOpen] = useState(false);
  const [precedentRequest, setPrecedentRequest] = useState(null); // set by a Case File Updater alert
  const Active = VIEWS[view];
  const go = (v) => { setView(v); window.scrollTo({ top: 0, behavior: "smooth" }); };
  const goHome = () => { setScanKey((k) => k + 1); setPrecedentRequest(null); go("scan"); };
  const openPrecedent = (request) => { setPrecedentRequest(request); go("precedent"); };

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-30 border-b border-gray-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-2.5">
          <Brand onHome={goHome} />
          <nav aria-label="Main" className="-mx-1 flex max-w-full flex-wrap gap-1 px-1 sm:flex-nowrap sm:overflow-x-auto">
            {TABS.map(([id, label]) => (
              <button key={id} onClick={() => go(id)} aria-current={view === id ? "page" : undefined}
                className={`shrink-0 whitespace-nowrap rounded-md px-2.5 py-1.5 text-[0.95rem] font-medium sm:px-3.5 sm:py-2 sm:text-[1.05rem] ${view === id ? "bg-navy text-white" : "text-slate-700 hover:bg-slate-100"}`}>
                {label}
              </button>
            ))}
          </nav>
          <div className="flex items-center gap-1">
            <UtilityLink icon="layers" label="How it works" onClick={() => go("how")} active={view === "how"} />
            <UtilityLink icon="briefcase" label="Plans & Pricing" onClick={() => setPricingOpen(true)} />
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">
        <Active key={view === "scan" ? `scan-${scanKey}` : view} onOpenPrecedent={openPrecedent} request={precedentRequest}
          onOpenPricing={() => setPricingOpen(true)} />
      </main>
      <Footer onHow={() => go("how")} onPricing={() => setPricingOpen(true)} />
      <PricingModal open={pricingOpen} onClose={() => setPricingOpen(false)} onStartFree={() => { setPricingOpen(false); goHome(); }} />
    </div>
  );
}
