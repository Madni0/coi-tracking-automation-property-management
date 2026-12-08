import base64
import os
import tempfile
from datetime import date, timedelta

os.environ["COI_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")

import pytest
from fastapi.testclient import TestClient

import app as coi_app
from coi_extract import extract
from compliance import check, reminder_due
from sample_cois import demo_files, make_coi

TODAY = date.today()


@pytest.fixture()
def client():
    coi_app.init_db(fresh=True)
    with TestClient(coi_app.app) as c:
        yield c


def token(client, name):
    return next(v["token"] for v in client.get("/api/vendors").json() if v["name"] == name)


def test_extracts_limits_dates_and_wording():
    coi = extract(demo_files()["ridgeline-roofing-coi.pdf"])
    gl = coi["policies"]["general_liability"]
    assert coi["insured"] == "Ridgeline Roofing LLC"
    assert gl["each_occurrence"] == 1_000_000 and gl["aggregate"] == 1_000_000
    assert gl["expires"] == (TODAY + timedelta(days=365)).isoformat()
    assert coi["policies"]["auto"]["combined_single_limit"] == 1_000_000
    assert "workers_comp" in coi["policies"]


def test_low_aggregate_and_missing_additional_insured_are_flagged():
    r = check(extract(demo_files()["ridgeline-roofing-coi.pdf"]))
    failed = {c["label"] for c in r["checks"] if not c["ok"]}
    assert r["status"] == "non_compliant"
    assert failed == {"General liability, aggregate", "Additional insured"}


def test_corrected_certificate_is_compliant():
    r = check(extract(demo_files()["ridgeline-roofing-coi-updated.pdf"]))
    assert r["status"] == "compliant" and r["issues"] == 0


def test_missing_workers_comp_and_auto_flagged():
    pdf = make_coi("Test Co", 1_000_000, 2_000_000, None, False, "Northgate Property Management", TODAY + timedelta(days=200))
    failed = {c["label"] for c in check(extract(pdf))["checks"] if not c["ok"]}
    assert failed == {"Auto liability, combined single limit", "Workers compensation"}


def test_expired_and_expiring_status():
    soon = make_coi("A", 1_000_000, 2_000_000, 1_000_000, True, "Northgate Property Management", TODAY + timedelta(days=10))
    gone = make_coi("B", 1_000_000, 2_000_000, 1_000_000, True, "Northgate Property Management", TODAY - timedelta(days=1))
    assert check(extract(soon))["status"] == "expiring"
    assert check(extract(gone))["status"] == "non_compliant"


def test_upload_flow_updates_dashboard_and_emails_vendor(client):
    t = token(client, "Ridgeline Roofing LLC")
    files = demo_files()
    r = client.post(f"/api/upload/{t}", files={"file": ("coi.pdf", files["ridgeline-roofing-coi.pdf"], "application/pdf")}).json()
    assert r["status"] == "non_compliant" and r["issues"] == 2
    mail = client.get("/api/outbox").json()[0]
    assert mail["to_email"] == "marcus@ridgeline.example"
    assert "general aggregate limit to $2,000,000" in mail["body"]
    assert "additional insured" in mail["body"]
    r2 = client.post(f"/api/upload/{t}", files={"file": ("coi2.pdf", files["ridgeline-roofing-coi-updated.pdf"], "application/pdf")}).json()
    assert r2["status"] == "compliant"
    row = next(v for v in client.get("/api/vendors").json() if v["token"] == t)
    assert row["status"] == "compliant" and row["days_left"] == 365


def test_rejects_non_pdf_and_unknown_link(client):
    t = token(client, "Ridgeline Roofing LLC")
    assert client.post(f"/api/upload/{t}", files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 400
    assert client.post("/api/upload/nope", files={"file": ("x.pdf", b"%PDF", "application/pdf")}).status_code == 404


def test_inbound_email_matches_vendor_by_sender(client):
    pdf = demo_files()["ridgeline-roofing-coi-updated.pdf"]
    body = {"from_email": "Marcus@Ridgeline.example", "filename": "coi.pdf", "content_base64": base64.b64encode(pdf).decode()}
    assert client.post("/api/inbound-email", json=body).json()["status"] == "compliant"
    body["from_email"] = "stranger@example.com"
    assert client.post("/api/inbound-email", json=body).status_code == 404


def test_reminders_sent_once_per_mark(client):
    first = client.post("/api/run-reminders").json()["sent"]
    names = {s["vendor"]: s["reminder"] for s in first}
    assert names == {"Ridgeline Roofing LLC": 0, "Clearwater Plumbing": 14}
    assert client.post("/api/run-reminders").json()["sent"] == []
    later = (TODAY + timedelta(days=6)).isoformat()
    again = client.post(f"/api/run-reminders?today={later}").json()["sent"]
    assert again == [{"vendor": "Clearwater Plumbing", "days_left": 6, "reminder": 7}]


def test_reminder_marks():
    assert [reminder_due(d) for d in (45, 30, 20, 14, 8, 7, 1, 0, -2)] == [None, 30, 30, 14, 14, 7, 7, 0, 0]
