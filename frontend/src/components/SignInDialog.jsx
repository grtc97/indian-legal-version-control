import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import Icon from "./Icon.jsx";

const FIELD = "mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-base";

// Accessible dialog: focus moves to the first field and stays inside, Esc closes, focus returns to the trigger.
export default function SignInDialog({ open, reason, onClose, onSignedIn }) {
  const boxRef = useRef(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return undefined;
    setPassword(""); setError(null);
    const trigger = document.activeElement;
    boxRef.current?.querySelector("input")?.focus();
    const onKey = (e) => {
      if (e.key === "Escape") onCloseRef.current();
      if (e.key !== "Tab" || !boxRef.current) return;
      const stops = [...boxRef.current.querySelectorAll("button, input")].filter((el) => !el.disabled);
      const edge = e.shiftKey ? stops[0] : stops[stops.length - 1];
      if (document.activeElement === edge) { e.preventDefault(); (e.shiftKey ? stops[stops.length - 1] : stops[0]).focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (trigger instanceof HTMLElement) trigger.focus();
    };
  }, [open]);

  if (!open) return null;

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      onSignedIn(await api.login(username, password));
    } catch (err) {
      setError(err.message);
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <section ref={boxRef} role="dialog" aria-modal="true" aria-labelledby="signin-title" className="w-full max-w-md rounded-2xl bg-canvas p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id="signin-title" className="font-serif text-2xl font-semibold">Sign in</h2>
            {reason && <p className="mt-1 text-sm text-slate-700">{reason}</p>}
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-2 text-slate-600 ring-1 ring-gray-200 hover:bg-white">
            <Icon name="x" className="h-5 w-5" />
          </button>
        </div>
        <form onSubmit={submit} className="mt-4 space-y-4">
          <label className="block text-sm font-medium">Username
            <input className={FIELD} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username"
              autoCapitalize="none" spellCheck={false} required maxLength={64} />
          </label>
          <label className="block text-sm font-medium">Password
            <input className={FIELD} type="password" value={password} onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password" required maxLength={200} />
          </label>
          {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-repealed">{error}</p>}
          <button disabled={busy} className="w-full rounded-lg bg-navy px-4 py-2.5 font-medium text-white hover:bg-slate-700 disabled:opacity-50">
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
        <p className="mt-4 text-xs text-slate-600">Accounts are created by LexDiff. The sample cases and law look-up work without one.</p>
      </section>
    </div>
  );
}
