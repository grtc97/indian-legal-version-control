# LexDiff: Indian Legal Version Control

Version control for Indian law. Upload a case document and the app finds every statutory citation, decides which
version of the law applies to *that* case (by offence date, FIR date, filing date and state), and drafts verified
corrections that the lawyer accepts or rejects.

It is built for the 1 July 2024 change from the IPC, CrPC and Indian Evidence Act to the BNS, BNSS and BSA, where a
find-and-replace is legally wrong: older offences stay under the IPC, procedure depends on what was pending on that
date, and High Courts disagree on some transitions.

## Main features

- **Case File Updater:** every citation gets a status (Valid · Renumbered · Changed · Repealed · Old law still applies ·
  Needs review) with reasons and sources; verified redlines to accept or keep; a `.docx` redline report with a review
  summary. Unsettled points are never changed automatically: the lawyer sees a verified preview instead.
- **Law Diff:** old vs new provision side by side, the key change, a plain-English explanation and the official source.
- **Jurisdiction Comparator:** the same conduct across states (Bihar vs Uttar Pradesh liquor law, with amendment
  history) and a drafting checklist for moving a draft between them.
- **Precedent Impact:** when a binding higher-court order arrives after a petition was drafted, it explains binding vs
  persuasive authority (Article 141), proposes petition updates and next-hearing arguments, and verifies every citation.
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
uvicorn app.main:app --reload --port 8080

cd ../frontend                    # second terminal
npm install
npm run dev                       # http://localhost:5173
```

Without an API key the app still runs on its deterministic fallbacks. Sample case documents are in `samples/`.

> Drafting assistance, not legal advice. Every change must be reviewed by a lawyer before filing.
