"""COI Tracker Agent: certificate of insurance tracking for property managers.

Vendors upload their certificate (or n8n forwards it from an email). The
agent reads the PDF, checks every limit against your requirements, emails
the vendor the exact fixes, and keeps a live dashboard of who is
compliant, expiring or blocked. Emails are SIMULATED (saved to an outbox
table); set N8N_WEBHOOK_URL to send events to n8n for real email/Slack.

Run: uvicorn app:app --port 8000   then open http://127.0.0.1:8000/
"""
from __future__ import annotations

import base64
from contextlib import asynccontextmanager
import json
import os
import sqlite3
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from coi_extract import extract
from compliance import REQUIREMENTS, check, reminder_due, vendor_email

HERE = Path(__file__).parent
DB = Path(os.getenv("COI_DB", HERE / "coi.db"))
BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8000")



def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS vendors(id INTEGER PRIMARY KEY, name TEXT, trade TEXT, contact TEXT,
  email TEXT UNIQUE, token TEXT UNIQUE, status TEXT, earliest_expiry TEXT, issues INTEGER DEFAULT 0,
  last_checked TEXT, last_result TEXT, last_reminder INTEGER);
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, ts TEXT, vendor_id INTEGER, kind TEXT,
  to_email TEXT, subject TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts TEXT, vendor_id INTEGER, kind TEXT, text TEXT);
"""

# Fictional vendors for the demo: (name, trade, contact, email, gl_occ, gl_agg, auto, wc, ai, days_to_expiry)
SEED = [
    ("Brightline Electric Co.", "Electrical", "Dana Brooks", "dana@brightline.example", 1_000_000, 2_000_000, 1_000_000, True, True, 214),
    ("Ridgeline Roofing LLC", "Roofing", "Marcus Reed", "marcus@ridgeline.example", 1_000_000, 2_000_000, 1_000_000, True, True, -3),
    ("Clearwater Plumbing", "Plumbing", "Sofia Grant", "sofia@clearwater.example", 1_000_000, 2_000_000, 1_000_000, True, True, 12),
    ("Evergreen Landscaping", "Landscaping", "Tom Hale", "tom@evergreen.example", 1_000_000, 2_000_000, 1_000_000, True, True, 156),
    ("Summit HVAC Services", "HVAC", "Priya Shah", "priya@summithvac.example", 1_000_000, 2_000_000, 1_000_000, True, True, 301),
    ("Oakridge Painting", "Painting", "Leo Martin", "leo@oakridge.example", 500_000, 1_000_000, 1_000_000, False, True, 88),
]


def seed_coi(gl_occ, gl_agg, auto, wc, ai, days, today):
    exp = (today + timedelta(days=days)).isoformat()
    pol = {"general_liability": {"each_occurrence": gl_occ, "aggregate": gl_agg, "expires": exp},
           "auto": {"combined_single_limit": auto, "expires": exp}}
    if wc:
        pol["workers_comp"] = {"each_accident": 500_000, "expires": exp}
    text = f"{REQUIREMENTS['company']} is included as additional insured." if ai else ""
    return {"policies": pol, "additional_insured_text": text}


def init_db(today: date | None = None, fresh: bool = False) -> None:
    today = today or date.today()
    if fresh and DB.exists():
        DB.unlink()
    con = db()
    con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM vendors").fetchone():
        for i, (name, trade, contact, email, *coi) in enumerate(SEED, 1):
            result = check(seed_coi(*coi, today), today)
            token = f"v{i}-" + uuid.uuid5(uuid.NAMESPACE_DNS, email).hex[:10]
            con.execute("INSERT INTO vendors(name,trade,contact,email,token,status,earliest_expiry,issues,last_checked,last_result)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (name, trade, contact, email, token, result["status"], result["earliest_expiry"],
                         result["issues"], (today - timedelta(days=20)).isoformat(), json.dumps(result)))
    con.commit()
    con.close()


def notify_n8n(event: dict) -> None:
    url = os.getenv("N8N_WEBHOOK_URL")
    if not url:
        return
    import httpx
    try:
        httpx.post(url, json=event, timeout=5)
    except httpx.HTTPError:
        pass  # the dashboard and outbox still have the event


def process_coi(vendor: sqlite3.Row, data: bytes, filename: str, source: str) -> dict:
    t0 = time.perf_counter()
    coi = extract(data)
    result = check(coi)
    result["extracted"] = coi
    result["filename"] = filename
    link = f"{BASE_URL}/upload/{vendor['token']}"
    mail = vendor_email(dict(vendor), result, link)
    ms = round((time.perf_counter() - t0) * 1000, 1)
    result["processing_ms"] = ms
    ts = now()
    con = db()
    con.execute("UPDATE vendors SET status=?, earliest_expiry=?, issues=?, last_checked=?, last_result=?, last_reminder=NULL WHERE id=?",
                (result["status"], result["earliest_expiry"], result["issues"], ts, json.dumps(result), vendor["id"]))
    con.execute("INSERT INTO outbox(ts,vendor_id,kind,to_email,subject,body) VALUES(?,?,?,?,?,?)",
                (ts, vendor["id"], "fix_request" if result["issues"] else "confirmation", mail["to"], mail["subject"], mail["body"]))
    label = {"non_compliant": f"{result['issues']} issue(s) found", "expiring": "valid but expiring soon",
             "compliant": "compliant"}[result["status"]]
    con.execute("INSERT INTO events(ts,vendor_id,kind,text) VALUES(?,?,?,?)",
                (ts, vendor["id"], "coi_checked", f"{vendor['name']}: certificate checked via {source}, {label}"))
    con.commit()
    con.close()
    notify_n8n({"type": "coi_checked", "vendor": vendor["name"], "status": result["status"],
                "issues": result["issues"], "email": mail})
    return {"vendor": vendor["name"], **result, "email": mail}


@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="COI Tracker Agent", lifespan=lifespan)


@app.get("/")
def dashboard():
    return FileResponse(HERE / "static" / "dashboard.html")


@app.get("/upload/{token}")
def upload_page(token: str):
    return FileResponse(HERE / "static" / "upload.html")


@app.get("/api/requirements")
def requirements():
    return REQUIREMENTS


@app.get("/api/vendors")
def vendors():
    con = db()
    rows = [dict(r) for r in con.execute("SELECT * FROM vendors ORDER BY id")]
    con.close()
    today = date.today()
    for r in rows:
        r["last_result"] = json.loads(r["last_result"]) if r["last_result"] else None
        r["days_left"] = (date.fromisoformat(r["earliest_expiry"]) - today).days if r["earliest_expiry"] else None
    return rows


@app.get("/api/vendor/{token}")
def vendor_by_token(token: str):
    con = db()
    v = con.execute("SELECT id,name,contact,status,earliest_expiry FROM vendors WHERE token=?", (token,)).fetchone()
    con.close()
    if not v:
        raise HTTPException(404, "unknown link")
    return {**dict(v), "company": REQUIREMENTS["company"]}


@app.get("/api/outbox")
def outbox(limit: int = 20):
    con = db()
    rows = [dict(r) for r in con.execute("SELECT * FROM outbox ORDER BY id DESC LIMIT ?", (limit,))]
    con.close()
    return rows


@app.get("/api/events")
def events(limit: int = 20):
    con = db()
    rows = [dict(r) for r in con.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))]
    con.close()
    return rows


@app.post("/api/upload/{token}")
async def upload(token: str, file: UploadFile = File(...)):
    con = db()
    v = con.execute("SELECT * FROM vendors WHERE token=?", (token,)).fetchone()
    con.close()
    if not v:
        raise HTTPException(404, "unknown link")
    data = await file.read()
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "please upload the certificate as a PDF")
    return process_coi(v, data, file.filename, "upload link")


class InboundEmail(BaseModel):
    from_email: str
    filename: str
    content_base64: str


@app.post("/api/inbound-email")
def inbound_email(msg: InboundEmail):
    """n8n (Gmail/IMAP trigger) posts the vendor's email attachment here."""
    con = db()
    v = con.execute("SELECT * FROM vendors WHERE lower(email)=lower(?)", (msg.from_email,)).fetchone()
    con.close()
    if not v:
        raise HTTPException(404, "sender is not a known vendor")
    return process_coi(v, base64.b64decode(msg.content_base64), msg.filename, "email")


@app.post("/api/run-reminders")
def run_reminders(today: str | None = None):
    """Daily job (n8n Schedule node or cron): 30/14/7/0-day expiry reminders, no duplicates."""
    day = date.fromisoformat(today) if today else date.today()
    con = db()
    sent = []
    for v in con.execute("SELECT * FROM vendors").fetchall():
        if not v["earliest_expiry"]:
            continue
        days_left = (date.fromisoformat(v["earliest_expiry"]) - day).days
        mark = reminder_due(days_left)
        if mark is None or (v["last_reminder"] is not None and v["last_reminder"] <= mark):
            continue
        link = f"{BASE_URL}/upload/{v['token']}"
        if days_left < 0:
            subject, when = "Your certificate of insurance has expired", f"expired {-days_left} day(s) ago"
            con.execute("UPDATE vendors SET status='non_compliant' WHERE id=?", (v["id"],))
        else:
            subject, when = f"Your certificate of insurance expires in {days_left} day(s)", f"expires on {v['earliest_expiry']}"
        body = (f"Hi {v['contact'].split()[0]},\n\nYour certificate on file with {REQUIREMENTS['company']} {when}. "
                f"Please upload the renewed certificate here: {link}\n\n{REQUIREMENTS['company']}")
        ts = now()
        con.execute("INSERT INTO outbox(ts,vendor_id,kind,to_email,subject,body) VALUES(?,?,?,?,?,?)",
                    (ts, v["id"], f"reminder_{mark}", v["email"], subject, body))
        con.execute("INSERT INTO events(ts,vendor_id,kind,text) VALUES(?,?,?,?)",
                    (ts, v["id"], "reminder", f"{v['name']}: reminder sent ({when})"))
        con.execute("UPDATE vendors SET last_reminder=? WHERE id=?", (mark, v["id"]))
        sent.append({"vendor": v["name"], "days_left": days_left, "reminder": mark})
    con.commit()
    con.close()
    for s in sent:
        notify_n8n({"type": "reminder", **s})
    return {"sent": sent}


@app.post("/api/reset")
def reset():
    """Demo only: restore the fictional seed data."""
    init_db(fresh=True)
    return {"ok": True}
