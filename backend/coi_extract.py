"""Read a Certificate of Insurance (COI) PDF and pull out the fields a
property manager checks: insured, policies, limits, expiry dates and the
certificate holder / additional insured wording.

The rule-based parser targets the text layout of ACORD 25-style
certificates (the common US "Certificate of Liability Insurance").
Real certificates vary between brokers, so an optional LLM fallback is
included: set OPENAI_API_KEY and fields the parser could not find are
filled from the model's JSON answer. The demo runs without any API key.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from io import BytesIO

from pypdf import PdfReader

MONEY = r"\$\s?([\d,]+)"
DATE = r"(\d{1,2}/\d{1,2}/\d{4})"


def pdf_to_text(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _money(value: str | None) -> int | None:
    return int(value.replace(",", "")) if value else None


def _date(value: str | None) -> str | None:
    if not value:
        return None
    return datetime.strptime(value, "%m/%d/%Y").date().isoformat()


def _section(text: str, start: str, stops: list[str]) -> str:
    """Return the text between a section heading and the next heading."""
    m = re.search(start, text, re.I)
    if not m:
        return ""
    rest = text[m.end():]
    end = len(rest)
    for s in stops:
        n = re.search(s, rest, re.I)
        if n:
            end = min(end, n.start())
    return rest[:end]


HEADINGS = [
    r"COMMERCIAL GENERAL LIABILITY",
    r"AUTOMOBILE LIABILITY",
    r"UMBRELLA LIAB",
    r"WORKERS COMPENSATION",
    r"DESCRIPTION OF OPERATIONS(?: / LOCATIONS / VEHICLES)?",
    r"CERTIFICATE HOLDER",
]


def parse_coi_text(text: str) -> dict:
    flat = re.sub(r"[ \t]+", " ", text)
    out: dict = {"policies": {}}

    m = re.search(r"INSURED\s*:?\s*\n?\s*([^\n]+)", flat)
    out["insured"] = m.group(1).strip() if m else None

    gl = _section(flat, HEADINGS[0], HEADINGS[1:])
    if gl:
        exp = re.findall(DATE, gl)
        out["policies"]["general_liability"] = {
            "each_occurrence": _money((re.search(r"EACH OCCURRENCE\s*" + MONEY, gl, re.I) or [None, None])[1]),
            "aggregate": _money((re.search(r"GENERAL AGGREGATE\s*" + MONEY, gl, re.I) or [None, None])[1]),
            "expires": _date(exp[-1]) if exp else None,
        }

    auto = _section(flat, HEADINGS[1], HEADINGS[2:])
    if auto:
        exp = re.findall(DATE, auto)
        out["policies"]["auto"] = {
            "combined_single_limit": _money((re.search(r"COMBINED SINGLE LIMIT\s*" + MONEY, auto, re.I) or [None, None])[1]),
            "expires": _date(exp[-1]) if exp else None,
        }

    wc = _section(flat, HEADINGS[3], HEADINGS[4:])
    if wc and re.search(r"POLICY", wc, re.I):
        exp = re.findall(DATE, wc)
        out["policies"]["workers_comp"] = {
            "each_accident": _money((re.search(r"EACH ACCIDENT\s*" + MONEY, wc, re.I) or [None, None])[1]),
            "expires": _date(exp[-1]) if exp else None,
        }

    desc = _section(flat, HEADINGS[4], HEADINGS[5:])
    out["additional_insured_text"] = " ".join(desc.split()) or None
    holder = _section(flat, HEADINGS[5], [r"AUTHORIZED REPRESENTATIVE", r"ACORD 25"])
    out["certificate_holder"] = " ".join(holder.split()) or None
    return out


def llm_fill_missing(text: str, parsed: dict) -> dict:
    """Optional: ask an LLM for fields the parser missed (needs OPENAI_API_KEY)."""
    key = os.getenv("OPENAI_API_KEY")
    if not key or ("general_liability" in parsed["policies"] and parsed.get("insured")):
        return parsed
    import httpx  # imported lazily so the demo has no hard dependency on it

    prompt = (
        "Extract from this certificate of insurance JSON with keys insured, "
        "policies.general_liability{each_occurrence,aggregate,expires}, "
        "policies.auto{combined_single_limit,expires}, policies.workers_comp{each_accident,expires}, "
        "additional_insured_text, certificate_holder. Money as integers, dates YYYY-MM-DD.\n\n" + text[:12000]
    )
    r = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
              "response_format": {"type": "json_object"},
              "messages": [{"role": "user", "content": prompt}]},
        timeout=60,
    )
    r.raise_for_status()
    ai = json.loads(r.json()["choices"][0]["message"]["content"])
    for k, v in ai.items():
        if k == "policies":
            for pk, pv in (v or {}).items():
                parsed["policies"].setdefault(pk, pv)
        elif not parsed.get(k):
            parsed[k] = v
    parsed["used_llm"] = True
    return parsed


def extract(data: bytes) -> dict:
    text = pdf_to_text(data)
    parsed = parse_coi_text(text)
    return llm_fill_missing(text, parsed)
