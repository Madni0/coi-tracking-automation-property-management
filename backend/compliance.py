"""Check an extracted COI against the property manager's insurance
requirements and write the email that tells the vendor exactly what to fix."""
from __future__ import annotations

from datetime import date

# Fictional company used in the demo. Change to your own requirements.
REQUIREMENTS = {
    "company": "Northgate Property Management",
    "gl_each_occurrence": 1_000_000,
    "gl_aggregate": 2_000_000,
    "auto_csl": 1_000_000,
    "workers_comp_required": True,
    "expiring_window_days": 30,
}


def money(n: int | None) -> str:
    return "not found" if n is None else f"${n:,.0f}"


def check(coi: dict, today: date | None = None, req: dict = REQUIREMENTS) -> dict:
    today = today or date.today()
    checks: list[dict] = []

    def add(label, ok, found, need, fix=None):
        checks.append({"label": label, "ok": bool(ok), "found": found, "need": need, "fix": fix})

    p = coi.get("policies", {})
    gl = p.get("general_liability") or {}
    add("General liability, each occurrence",
        (gl.get("each_occurrence") or 0) >= req["gl_each_occurrence"],
        money(gl.get("each_occurrence")), money(req["gl_each_occurrence"]),
        f"Raise general liability each-occurrence limit to {money(req['gl_each_occurrence'])}")
    add("General liability, aggregate",
        (gl.get("aggregate") or 0) >= req["gl_aggregate"],
        money(gl.get("aggregate")), money(req["gl_aggregate"]),
        f"Raise general aggregate limit to {money(req['gl_aggregate'])}")

    auto = p.get("auto") or {}
    add("Auto liability, combined single limit",
        (auto.get("combined_single_limit") or 0) >= req["auto_csl"],
        money(auto.get("combined_single_limit")), money(req["auto_csl"]),
        f"Add auto liability of at least {money(req['auto_csl'])}")

    if req["workers_comp_required"]:
        add("Workers compensation", bool(p.get("workers_comp")),
            "listed" if p.get("workers_comp") else "not listed", "required",
            "Add workers compensation coverage to the certificate")

    ai_text = (coi.get("additional_insured_text") or "").lower()
    named = req["company"].lower() in ai_text and "additional insured" in ai_text
    add("Additional insured", named,
        "named" if named else "not named", req["company"],
        f"List {req['company']} as additional insured in the description box")

    expiries = [v.get("expires") for v in p.values() if v and v.get("expires")]
    earliest = min(expiries) if expiries else None
    days_left = (date.fromisoformat(earliest) - today).days if earliest else None
    add("Policies in force", days_left is not None and days_left >= 0,
        earliest or "no dates", "not expired", "Send a renewed certificate (a policy has expired)")

    issues = [c for c in checks if not c["ok"]]
    if issues:
        status = "non_compliant"
    elif days_left is not None and days_left <= req["expiring_window_days"]:
        status = "expiring"
    else:
        status = "compliant"
    return {"status": status, "checks": checks, "issues": len(issues),
            "earliest_expiry": earliest, "days_left": days_left}


def vendor_email(vendor: dict, result: dict, link: str, req: dict = REQUIREMENTS) -> dict:
    name = vendor["contact"].split()[0]
    if result["status"] == "non_compliant":
        fixes = "\n".join(f"- {c['fix']} (found: {c['found']})" for c in result["checks"] if not c["ok"])
        subject = f"Action needed: your certificate of insurance for {req['company']}"
        body = (f"Hi {name},\n\nThanks for sending your certificate. Before we can schedule work, "
                f"please ask your insurance agent to update it:\n{fixes}\n\n"
                f"Upload the updated certificate here: {link}\n\n{req['company']}")
    else:
        subject = "Certificate of insurance received - you're all set"
        body = (f"Hi {name},\n\nYour certificate meets our requirements. It is on file until "
                f"{result['earliest_expiry']}. We'll remind you before it expires.\n\n{req['company']}")
    return {"to": vendor["email"], "subject": subject, "body": body}


def reminder_due(days_left: int | None) -> int | None:
    """Which reminder (30/14/7/0 days) is due for this many days left."""
    if days_left is None:
        return None
    for mark in (0, 7, 14, 30):
        if days_left <= mark:
            return mark
    return None
