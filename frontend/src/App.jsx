import { useEffect, useState } from "react";
import { api } from "./api.js";
import Icon from "./components/Icon.jsx";
import ScannerView from "./components/ScannerView.jsx";
import HowItWorks from "./components/HowItWorks.jsx";
import PrecedentView from "./components/PrecedentView.jsx";
import PricingModal from "./components/PricingModal.jsx";
import LookupView from "./components/LookupView.jsx";
import ReviewView from "./components/ReviewView.jsx";
import SignInDialog from "./components/SignInDialog.jsx";
import WatchView from "./components/WatchView.jsx";
import { getToken, onSignedOut, setToken } from "./session.js";

// Primary navigation. "How it works", pricing and the account are utility links. Review appears for lawyers and admins.
const TABS = [
  ["scan", "Case File Updater"],
  ["precedent", "Precedent Impact"],
  ["lookup", "Look up the law"],
  ["watch", "Case watch"],
];
const VIEWS = { scan: ScannerView, precedent: PrecedentView, lookup: LookupView, watch: WatchView, review: ReviewView, how: HowItWorks };
const canReview = (user) => ["lawyer", "admin"].includes(user?.role);

// Small, honest system indicator for the footer, shown only once /api/health has answered.
function SystemIndicator() {
  const [health, setHealth] = useState(null);
  useEffect(() => { api.health().then(setHealth).catch(() => setHealth(false)); }, []);
  if (health === null) return null;
  if (health === false) return <span className="text-review">Service check failed</span>;
  const aiOn = health.gemini_configured && health.ai.state === "on";
  const paused = health.ai.state.startsWith("paused") ? "AI paused for today, rules still work" : "Gemini off";
  const parts = [health.law_source === "bigquery" ? "BigQuery" : "Bundled law data", aiOn ? "Gemini live" : paused];
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={`h-1.5 w-1.5 rounded-full ${aiOn ? "bg-verified" : "bg-review"}`} aria-hidden="true" />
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
      className={`inline-flex items-center gap-1.5 rounded-md whitespace-nowrap px-2 py-2 text-[0.95rem] ${active ? "font-medium text-navy" : "text-slate-600 hover:text-navy"}`}>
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
  const [user, setUser] = useState(null);
  const [signIn, setSignIn] = useState(null);         // {reason, then}: the sign-in dialog and what to do after it
  const [alerts, setAlerts] = useState(0);            // watched cases with something to check
  const shownView = view === "review" && !canReview(user) ? "scan" : view;
  const Active = VIEWS[shownView];

  useEffect(() => {
    if (getToken()) api.me().then((d) => setUser(d.user)).catch(() => {}); // an ended session is handled by onSignedOut
    return onSignedOut(() => { setUser(null); setAlerts(0); });
  }, []);
  useEffect(() => {
    if (user) api.watches().then((d) => setAlerts(d.watches.filter((w) => w.alerts.length).length)).catch(() => {});
  }, [user]);

  // Run `then` now if signed in, otherwise after the person signs in.
  const requireSignIn = (reason, then = () => {}) => (user ? then() : setSignIn({ reason, then }));
  const signOut = () => { setToken(null); goHome(); }; // also clears the document from the screen
  const signedIn = ({ token, user: who }) => {
    const { then } = signIn;
    setToken(token); setUser(who); setSignIn(null);
    then();
  };
  const go = (v) => { setView(v); window.scrollTo({ top: 0, behavior: "smooth" }); };
  const goHome = () => { setScanKey((k) => k + 1); setPrecedentRequest(null); go("scan"); };
  const openPrecedent = (request) => { setPrecedentRequest(request); go("precedent"); };

  return (
    <div className="flex min-h-screen flex-col">
      <header className="z-30 lg:sticky lg:top-0 border-b border-gray-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-2.5">
          <Brand onHome={goHome} />
          <nav aria-label="Main" className="-mx-1 flex max-w-full flex-wrap gap-1 px-1 sm:flex-nowrap sm:overflow-x-auto">
            {[...TABS, ...(canReview(user) ? [["review", "Review"]] : [])].map(([id, label]) => (
              <button key={id} onClick={() => go(id)} aria-current={shownView === id ? "page" : undefined}
                className={`shrink-0 whitespace-nowrap rounded-md px-2.5 py-1.5 text-[0.95rem] font-medium sm:px-3 sm:py-2 sm:text-base ${shownView === id ? "bg-navy text-white" : "text-slate-700 hover:bg-slate-100"}`}>
                {label}
                {id === "watch" && alerts > 0 && <span className="ml-1.5 rounded-full bg-review px-1.5 py-0.5 text-xs font-semibold text-white">{alerts}<span className="sr-only"> cases with changes</span></span>}
              </button>
            ))}
          </nav>
          <div className="flex flex-wrap items-center gap-1">
            {!user && ( // for visitors; the footer has both links for everyone
              <>
                <UtilityLink icon="layers" label="How it works" onClick={() => go("how")} active={view === "how"} />
                <UtilityLink icon="briefcase" label="Pricing" onClick={() => setPricingOpen(true)} />
              </>
            )}
            {user ? (
              <span className="inline-flex items-center gap-1.5 px-2 text-[0.95rem] text-slate-700">
                <Icon name="user" className="h-5 w-5" /><span className="max-w-44 truncate">{user.name}</span>
                <button onClick={signOut} className="rounded-md px-1.5 py-2 text-sm text-blue-700 hover:underline">Sign out</button>
              </span>
            ) : <UtilityLink icon="user" label="Sign in" onClick={() => requireSignIn(null)} />}
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">
        <Active key={shownView === "scan" ? `scan-${scanKey}` : shownView} user={user} requireSignIn={requireSignIn}
          onSignIn={() => requireSignIn(null)} onAlerts={setAlerts} onScan={goHome} onOpenPrecedent={openPrecedent} request={precedentRequest}
          onOpenPricing={() => setPricingOpen(true)} />
      </main>
      <Footer onHow={() => go("how")} onPricing={() => setPricingOpen(true)} />
      <SignInDialog open={Boolean(signIn)} reason={signIn?.reason} onClose={() => setSignIn(null)} onSignedIn={signedIn} />
      <PricingModal open={pricingOpen} onClose={() => setPricingOpen(false)} onStartFree={() => { setPricingOpen(false); goHome(); }} />
    </div>
  );
}
