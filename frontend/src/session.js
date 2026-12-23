// The sign-in token, kept for this browser tab only: closing the tab signs the person out on a shared computer.
const KEY = "lexdiff-token";
const listeners = new Set();

function safely(fn) {
  try { return fn(); } catch { return null; } // storage can be blocked (private mode, strict settings)
}

let token = safely(() => sessionStorage.getItem(KEY));

export const getToken = () => token;

export function setToken(value) {
  token = value;
  safely(() => (value ? sessionStorage.setItem(KEY, value) : sessionStorage.removeItem(KEY)));
  if (!value) listeners.forEach((fn) => fn());
}

// Called when the session ends, including when the server says it has expired.
export function onSignedOut(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
