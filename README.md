# LexDiff: Indian Legal Version Control

Version control for Indian law. Upload a case document and the app finds every statutory citation, decides which
version of the law applies to *that* case (by offence date, FIR date, filing date and state), and drafts verified
corrections that the lawyer accepts or rejects.

It is built for the 1 July 2024 change from the IPC, CrPC and Indian Evidence Act to the BNS, BNSS and BSA, where a
find-and-replace is legally wrong: older offences stay under the IPC, procedure depends on what was pending on that
date, and High Courts disagree on some transitions.

## Main features

- **Case File Updater:** every citation gets a status (Valid · Renumbered · Changed · Repealed · Struck down ·
  Not in force · Old law still applies · Needs review) with reasons and sources, and verified redlines to accept or keep.
  Export a `.docx` redline report, or your own Word file with the changes as tracked changes. Unsettled points are never
  changed automatically: the lawyer sees a verified preview instead.
- **Law Diff:** old vs new provision side by side, the key change, a plain-English explanation and the official source.
- **Section history:** a dated timeline for each section, joining the two ways a law changes: legislation (new and amended
  Acts, state amendments, ordinances) and precedent (rulings that strike down, read down or stay a section).
- **Precedent Impact:** when a binding higher-court order arrives after a petition was drafted, it explains binding vs
  persuasive authority (Article 141), proposes petition updates and next-hearing arguments, and verifies every citation.
- **Is this precedent still good law?** Warns when a document cites a judgment that a later court overruled, stayed or changed,
  and lists the citations it has no record of.
- **Look up the law:** what a section said on any date, without uploading a document.
- **Case watch:** saves a case's citations and dates (never the document) and shows which cases a new law or judgment affects.
- **Lawyer review:** a lawyer signs off each law record by name and date; editing the record cancels the sign-off.
- **Accounts and limits:** sign-in for uploads, daily limits per account, a per-visitor request limit, and a daily AI budget
  with an off switch. Samples and look-up stay open, and when the AI is paused the rules engine still answers.
- **Update agent:** scans official pages for new central and State Acts and for Supreme Court and High Court rulings (Delhi,
  Kerala and Allahabad so far), drafts records with quoted evidence, and adds one only after a person approves it.
- **Audit trace:** every result shows which AI model answered, each data lookup, the data source, the verifier result,
  tokens and timing.

Gemini reads each document, drafts the updates and explains every change; a deterministic rules engine confirms which law
applies, and a verifier checks every cited section and judgment against the data before the lawyer sees it.

## Tools and platforms

- **AI:** Google Gemini (structured output, function calling), prompts prototyped in Google AI Studio
- **Backend:** Python 3.12, FastAPI, python-docx, pypdf
- **Frontend:** React 19, Vite, Tailwind CSS
- **Cloud:** Google Cloud Run, Firebase Hosting, BigQuery, Secret Manager, Cloud Build
- **Development:** Google Antigravity with Google Agent Skills ([`.agents/skills/`](.agents/skills))

## Run locally

Requires Python 3.11+ and Node 20+.

```bash
cp .env.example .env              # optional: add a Gemini API key from Google AI Studio

cd backend
pip install -r requirements-backend.txt
pytest                            # tests (AI calls stubbed, free)
python -m eval.run_eval           # accuracy on the sample documents
python -m scripts.manage_accounts set <username> --role user --name "Full Name"   # needed to upload documents
uvicorn app.main:app --reload --port 8080

cd ../frontend                    # second terminal
npm install
npm run dev                       # http://localhost:5173
```

Without an API key the app still runs on its deterministic fallbacks. Sample case documents are in `samples/`.

More detail: [`backend/readme-backend.md`](backend/readme-backend.md) (request flow, modules, API, limits) and
[`frontend/readme-frontend.md`](frontend/readme-frontend.md) (screens, design system, accessibility).

> Drafting assistance, not legal advice. Every change must be reviewed by a lawyer before filing.
