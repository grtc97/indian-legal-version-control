import { useEffect, useState } from "react";
import { api } from "./api.js";
import Icon from "./components/Icon.jsx";
import ScannerView from "./components/ScannerView.jsx";
import ComparatorView from "./components/ComparatorView.jsx";
import HowItWorks from "./components/HowItWorks.jsx";
import PrecedentView from "./components/PrecedentView.jsx";

const TABS = [
  ["scan", "Impact Scanner", ScannerView],
  ["compare", "Jurisdiction Comparator", ComparatorView],
  ["precedent", "Precedent Impact", PrecedentView],
  ["how", "How it works", HowItWorks],
];

// Live, honest status from /api/health: provision count and where the law data comes from.
function StatusPill() {
  const [health, setHealth] = useState(null);
  useEffect(() => { api.health().then(setHealth).catch(() => setHealth(false)); }, []);
  if (health === null) return <span className="h-7 w-48 animate-pulse rounded-full bg-slate-100" aria-hidden="true" />;
  if (health === false) {
    return <span className="rounded-full bg-amber-50 px-3 py-1 text-xs font-medium text-review ring-1 ring-amber-200">Service unavailable</span>;
  }
  const cloud = health.law_source === "bigquery";
  return (
    <span className="inline-flex items-center gap-2 rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-verified ring-1 ring-emerald-200">
      <span className="h-2 w-2 rounded-full bg-verified" aria-hidden="true" />
      {health.law_rows} provisions · {cloud ? "BigQuery · Mumbai" : "bundled data"}
    </span>
  );
}

function Wordmark() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-navy text-white" aria-hidden="true">
        <Icon name="scale" className="h-5 w-5" />
      </span>
      <div className="leading-tight">
        <h1 className="font-serif text-xl font-semibold tracking-tight">LexDiff</h1>
        <p className="hidden text-[11px] text-slate-500 sm:block">Git for Indian law</p>
      </div>
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState("scan");
  const [precedentRequest, setPrecedentRequest] = useState(null); // set by a Scanner alert
  const Active = TABS.find(([id]) => id === tab)[2];
  const openPrecedent = (request) => {
    setPrecedentRequest(request);
    setTab("precedent");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  return (
    <>
      <header className="sticky top-0 z-30 border-b border-gray-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex min-h-14 max-w-7xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-2">
          <Wordmark />
          <nav aria-label="Main" className="-mx-1 flex max-w-full gap-1 overflow-x-auto px-1">
            {TABS.map(([id, label]) => (
              <button key={id} onClick={() => setTab(id)} aria-current={tab === id ? "page" : undefined}
                className={`shrink-0 whitespace-nowrap rounded-md px-3 py-1.5 text-sm font-medium ${tab === id ? "bg-navy text-white" : "text-slate-700 hover:bg-slate-100"}`}>
                {label}
              </button>
            ))}
          </nav>
          <StatusPill />
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-6"><Active onOpenPrecedent={openPrecedent} request={precedentRequest} /></main>
      <footer className="mx-auto max-w-7xl px-4 pb-8 text-xs text-slate-500">
        Drafting assistance for Indian legal professionals, not legal advice. Every suggested change is checked against
        curated bare-Act data; final filing responsibility remains with counsel.
      </footer>
    </>
  );
}
