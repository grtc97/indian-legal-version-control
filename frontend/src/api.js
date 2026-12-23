import { getToken, setToken } from "./session.js";

async function request(path, options = {}) {
  const token = getToken();
  const res = await fetch(path, token ? { ...options, headers: { ...options.headers, Authorization: `Bearer ${token}` } } : options);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch { /* not JSON */ }
    if (Array.isArray(detail)) detail = "Please check what you entered."; // FastAPI's list of field errors
    if (res.status === 401 && token && token === getToken()) { setToken(null); detail = "Your session has ended. Please sign in again."; }
    throw Object.assign(new Error(detail), { status: res.status });
  }
  return res;
}

const get = async (path) => (await request(path)).json();
const post = async (path, body) =>
  (await request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).json();
const query = (params) => new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();

export const api = {
  health: async () => (await request("/api/health")).json(),
  samples: async () => (await request("/api/samples")).json(),
  analyzeSample: async (id) => (await request(`/api/analyze/sample/${id}`, { method: "POST" })).json(),
  analyzeFile: async (file) => {
    const body = new FormData();
    body.append("file", file);
    return (await request("/api/analyze", { method: "POST", body })).json();
  },
  // `state` adds that state's own amendments to the section's timeline and hides other states'.
  law: async (act, section, state) =>
    (await request(`/api/law/${encodeURIComponent(act)}/${encodeURIComponent(section)}${state ? `?state=${encodeURIComponent(state)}` : ""}`)).json(),
  explain: async (act, section) =>
    (await request(`/api/law/${encodeURIComponent(act)}/${encodeURIComponent(section)}/explain`)).json(),
  onDate: (params) => get(`/api/on-date?${query(params)}`),
  authorities: (q) => get(`/api/authorities?${query({ q })}`),
  login: (username, password) => post("/api/login", { username, password }),
  me: () => get("/api/me"),
  review: () => get("/api/review"),
  decide: (id, body) => post(`/api/review/${encodeURIComponent(id)}`, body),
  watches: () => get("/api/watches"),
  addWatch: (body) => post("/api/watches", body),
  readWatch: (id) => post(`/api/watches/${id}/read`, {}),
  deleteWatch: (id) => request(`/api/watches/${id}`, { method: "DELETE" }),
  judgments: async () => (await request("/api/judgments")).json(),
  precedentImpact: async (payload) =>
    (await request("/api/precedents/impact", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })).json(),
  // Returns the .docx and the server's file name: LexDiff_<Report-Type>_<Source-Document>_<YYYY-MM-DD>_<HHMM>.docx
  exportDocx: async (payload) => {
    const res = await request("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const filename = res.headers.get("X-LexDiff-Filename") || "LexDiff_Report.docx";
    return { blob: await res.blob(), filename };
  },
  // The lawyer's own Word file with the accepted changes as tracked changes. Uploads are not stored, so the file is sent again.
  exportTracked: async ({ file, sampleId, accepted }) => {
    const body = new FormData();
    if (file) body.append("file", file); else body.append("sample_id", sampleId);
    body.append("accepted", JSON.stringify(accepted));
    const res = await request("/api/export/tracked", { method: "POST", body });
    const filename = res.headers.get("X-LexDiff-Filename") || "LexDiff_Tracked-Changes.docx";
    return { blob: await res.blob(), filename, summary: JSON.parse(res.headers.get("X-LexDiff-Tracked")) };
  },
};

// Save a downloaded file with its proper name.
export function saveFile({ blob, filename }) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
