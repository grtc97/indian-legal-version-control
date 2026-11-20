async function request(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch { /* not JSON */ }
    throw new Error(detail);
  }
  return res;
}

export const api = {
  health: async () => (await request("/api/health")).json(),
  samples: async () => (await request("/api/samples")).json(),
  analyzeSample: async (id) => (await request(`/api/analyze/sample/${id}`, { method: "POST" })).json(),
  analyzeFile: async (file) => {
    const body = new FormData();
    body.append("file", file);
    return (await request("/api/analyze", { method: "POST", body })).json();
  },
  law: async (act, section) => (await request(`/api/law/${encodeURIComponent(act)}/${encodeURIComponent(section)}`)).json(),
  explain: async (act, section) =>
    (await request(`/api/law/${encodeURIComponent(act)}/${encodeURIComponent(section)}/explain`)).json(),
  liquor: async () => (await request("/api/compare/liquor")).json(),
  judgments: async () => (await request("/api/judgments")).json(),
  precedentImpact: async (payload) =>
    (await request("/api/precedents/impact", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })).json(),
  liquorImpact: async (from, to) =>
    (await request(`/api/compare/liquor/impact?from_state=${encodeURIComponent(from)}&to_state=${encodeURIComponent(to)}`)).json(),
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
