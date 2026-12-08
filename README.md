# COI Tracking Automation for Property Management (Certificate of Insurance Tracker)

Open-source **certificate of insurance (COI) tracking** for property managers, landlords and general contractors. Vendors upload their insurance certificate (or email it). The app reads the PDF, checks every limit against your requirements, emails the vendor exactly what to fix, and keeps a live dashboard of who is compliant, expiring or blocked. Expiry reminders go out 30, 14, 7 and 0 days before a policy ends.

> Demo project with **fictional sample data** (Northgate Property Management, Ridgeline Roofing and the other vendors are made up). Emails are simulated in the demo (saved to an outbox table); connect n8n to send real email and Slack alerts.

[![Demo video: vendor uploads a certificate, 2 problems found, corrected certificate passes](docs/coi-tracker-thumbnail.jpg)](docs/coi-tracker-demo.mp4)

Demo video (29 s): [docs/coi-tracker-demo.mp4](docs/coi-tracker-demo.mp4)

## The problem

Property managers ask every vendor (roofers, plumbers, electricians, landscapers) for a certificate of insurance. Most teams still track them in a spreadsheet or a folder of PDFs. Nobody notices when a policy lapses, the limits are lower than the contract requires, or the property company is not named as additional insured, until there is a claim. Someone then spends hours each month chasing vendors and brokers by email.

## The solution

| Step | What happens |
|---|---|
| 1. Certificate arrives | Vendor opens a no-login upload link from their phone, or emails the PDF (n8n Gmail trigger forwards it). |
| 2. PDF is read | Insured name, general liability (each occurrence + aggregate), auto, workers compensation, expiry dates and additional insured wording are extracted. |
| 3. Rules are checked | Limits vs your minimums, required coverages, additional insured wording, expiry. Result: Compliant, Expiring soon, or Action needed. |
| 4. Vendor is told exactly what to fix | e.g. "Raise general aggregate limit to $2,000,000 (found: $1,000,000)". Sent by email via n8n. |
| 5. Dashboard + reminders | Live vendor list for the property manager; a daily job sends 30/14/7/0-day expiry reminders, never twice for the same mark. |

In the recorded demo run the PDF was read and checked in **6 ms** on the server (measured by the app; your times will differ).

## How it works

```
Vendor phone / email ──► FastAPI  /api/upload/<token>  or  /api/inbound-email
                              │
                              ├─ coi_extract.py   PDF text → fields (ACORD 25-style layout)
                              │                   optional LLM fallback (OPENAI_API_KEY)
                              ├─ compliance.py    requirements → checks → status + vendor email
                              ├─ SQLite           vendors, outbox, events
                              └─ N8N_WEBHOOK_URL  → n8n: email vendor + Slack alert
Dashboard (polls every 1 s)  ◄── /api/vendors
n8n Schedule (daily)  ──► /api/run-reminders  (30/14/7/0 days)
```

**Extraction:** the built-in parser reads the text layout of ACORD 25-style "Certificate of Liability Insurance" PDFs with no API cost. Certificates differ between brokers, so if `OPENAI_API_KEY` is set, any fields the parser misses are filled by an LLM returning JSON. Scanned (image-only) certificates need OCR first; that is not included.

**Requirements** are in `backend/compliance.py` (`REQUIREMENTS`): company name for additional insured, general liability each occurrence ($1M) and aggregate ($2M), auto ($1M), workers comp required, 30-day "expiring" window. Change them to match your contracts.

## Project structure

```
backend/
  app.py            FastAPI app: upload link, inbound email endpoint, reminders, dashboard API
  coi_extract.py    PDF → fields (+ optional LLM fallback)
  compliance.py     requirement checks, vendor email text, reminder schedule
  sample_cois.py    generates FICTIONAL sample certificates for the demo/tests
  static/           dashboard.html (property manager), upload.html (vendor, mobile-first)
  test_coi.py       10 pytest tests
n8n/
  coi-inbound-email-workflow.json          Gmail trigger → COI Tracker API
  coi-vendor-emails-slack-workflow.json    webhook → email vendor + Slack alert
  coi-daily-expiry-reminders-workflow.json daily schedule → /api/run-reminders
docs/
  coi-tracker-demo.mp4, coi-tracker-thumbnail.jpg
```

## Run it

```bash
cd backend
pip install -r ../requirements.txt
python sample_cois.py          # writes fictional sample PDFs to backend/sample_cois/
uvicorn app:app --port 8000
```

- Dashboard: http://127.0.0.1:8000/
- Vendor upload links: take a vendor's `token` from http://127.0.0.1:8000/api/vendors and open `http://127.0.0.1:8000/upload/<token>`. Upload `ridgeline-roofing-coi.pdf` (2 problems) and then `ridgeline-roofing-coi-updated.pdf` (compliant).
- Reminders: `curl -X POST http://127.0.0.1:8000/api/run-reminders`
- Reset demo data: `curl -X POST http://127.0.0.1:8000/api/reset`

Environment variables: `BASE_URL` (used in upload links), `N8N_WEBHOOK_URL` (send events to n8n), `OPENAI_API_KEY` / `OPENAI_MODEL` (optional extraction fallback), `COI_DB` (SQLite path).

The n8n workflows are templates (import them, then set `COI_TRACKER_URL`, `COI_FROM_EMAIL`, Gmail/SMTP/Slack credentials). They were not executed for the demo video.

## Tests

```bash
cd backend && python -m pytest -q
```

10 tests: field extraction from a PDF, low aggregate + missing additional insured flagged, corrected certificate passes, missing auto/workers comp, expired vs expiring, full upload flow (dashboard + vendor email), non-PDF and unknown link rejected, inbound email matched by sender, reminders sent once per mark, reminder schedule.

## Use cases

Property management companies, HOA managers, landlords with many contractors, general contractors tracking subcontractor insurance, facilities teams and franchise operators.

## Author

**Muhammad Madni**, AI and automation developer (n8n, Make.com, Python/FastAPI, AI agents, web and mobile apps).

- Portfolio: https://madniautomates.com
- LinkedIn: https://www.linkedin.com/in/muhammad-madni-215929371/
- GitHub: https://github.com/Madni0

Need COI tracking, vendor compliance or document-checking automation for your business? Get in touch through the portfolio.

## License

MIT. See [LICENSE](LICENSE). This is a demo, not insurance or legal advice; always confirm coverage with the vendor's insurer.
