# Frontend

React 19 + Vite 6 + Tailwind 4 web app. Dependencies are in `package.json` (commit `package-lock.json`: the
Dockerfile uses `npm ci`). Requires Node 20+.

```bash
npm install
npm run dev     # http://localhost:5173, proxies /api to the backend on :8080
npm run build   # writes dist/, which FastAPI serves at / (one container in production)
```

## Design system

- Fonts (Google Fonts): Source Serif 4 for headings and statutory text, Inter for UI, JetBrains Mono for section codes, dates and telemetry.
- Tokens in `src/index.css` (`@theme`): `canvas` #FAF9F6, `navy` #0F172A, `review` #B45309, `verified` #047857, `repealed` #B91C1C, `oldlaw` #5B21B6; `card` utility for surfaces.
- Icons: inline SVG only (`Icon.jsx`), always next to visible text.

## Components (`src/components/`)

| Component | What it does |
|---|---|
| `ScannerView` (Case File Updater) | Upload hero (drag-and-drop + 4 static sample cards) → KPI strip, case-facts bar, filterable citation table, Needs-review notice with new-code preview, diff-style redline cards (Accept edit / Keep original), sticky export bar; on desktop a sticky Law Diff inspector beside the table (`lg:grid-cols-12`), on small screens the drawer |
| `PipelineTrace` | Collapsible per-scan trace: model, `lookup_section` calls, data source, status, tokens, latency |
| `LawDiffDrawer` | `LawDiffPanel` (old vs new provision, key change, source link, plain-English analysis) used inline as the desktop inspector, and the modal drawer for small screens (focus moves in, Esc closes, focus returns) |
| `ComparatorView` | Row-by-row Bihar vs UP matrix (dry / wet state headers, sourced rows and links) + direction switcher with one drafting note per direction |
| `PrecedentView` | Precedent Impact tab: precedent chain timeline, apply-order control, petition-update diff cards (accept/reject), next-hearing argument cards, real-world confirmation, export |
| `HowItWorks` | Pipeline steps and the Google service behind each one |
| `StatusChip` | Citation status as icon + text |
| `Icon` | Inline SVG icons (no icon font): Unicode symbols render as empty boxes on some systems, so never use them for UI icons |

Downloads use the file name the server sets (`report_filename()` in `backend/app/export_docx.py`: report type, source document, date and time in IST), saved by `saveFile()` in `src/api.js`.

`src/api.js` is the only place that calls the backend; errors surface as `Error(detail)` from the API's JSON.

## Accessibility rules

- Status is never shown by colour alone (icon + text).
- Buttons have visible labels; toggles use `aria-pressed`; loading uses `role="status"`, errors `role="alert"`.
- Keyboard: visible focus ring (`index.css`); the drawer moves focus in, closes on Esc and returns focus.
- Every page shows "Drafting assistance, not legal advice."
