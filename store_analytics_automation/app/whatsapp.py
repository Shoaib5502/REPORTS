"""WhatsApp delivery adapters.

WHATSAPP_MODE:
  disabled - dry-run: logs exactly what would be sent, sends nothing (default)
  baileys  - unofficial WhatsApp-Web bridge (whatsapp-bridge/, QR-code login).
             This is the ONLY mode that can post PDFs into WhatsApp *groups*.
             It is unofficial and may risk number restrictions: use a dedicated
             test/SIM number, get IT/legal approval, and expect to re-scan the
             QR after logouts. One bridge connection serves all store groups.
  cloud    - official Meta WhatsApp Cloud API. Supports individual phone
             numbers only (no groups). The PDF is uploaded as media.
  twilio   - Twilio WhatsApp API. Individual numbers only; the PDF must be
             reachable at a public URL (PUBLIC_BASE_URL + this API's routes).

Store isolation: send_store_pdf only ever attaches that store's own PDF.
The company PDF is only sent via send_company_pdf to the HQ destination.
Mappings (store_id -> group/canal id) live in the store_whatsapp_map table.
"""
import os

import requests
from sqlalchemy import delete

from app.config import (
    BAILEYS_URL, BRIDGE_TOKEN, HQ_WHATSAPP_TO, META_ACCESS_TOKEN,
    META_API_VERSION, META_PHONE_NUMBER_ID, PUBLIC_BASE_URL, WHATSAPP_MODE,
    REPORTS, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM,
)
from app.db import WHATSAPP_MAP, engine


# --------------------------------------------------------------------------- #
# Mapping storage (store_id -> whatsapp_group_id)
# --------------------------------------------------------------------------- #
def get_mappings() -> dict:
    with engine.connect() as conn:
        rows = conn.execute(
            WHATSAPP_MAP.select().with_only_columns(
                WHATSAPP_MAP.c.store_id, WHATSAPP_MAP.c.whatsapp_group_id)
        ).fetchall()
    return {r.store_id: r.whatsapp_group_id for r in rows}


def upsert_mapping(store_id: str, whatsapp_group_id: str, group_name: str = None) -> None:
    with engine.begin() as conn:
        conn.execute(delete(WHATSAPP_MAP).where(WHATSAPP_MAP.c.store_id == store_id))
        conn.execute(WHATSAPP_MAP.insert(), [{
            "store_id": store_id, "whatsapp_group_id": whatsapp_group_id,
            "group_name": group_name,
        }])


def delete_mapping(store_id: str) -> bool:
    with engine.begin() as conn:
        res = conn.execute(delete(WHATSAPP_MAP).where(WHATSAPP_MAP.c.store_id == store_id))
    return bool(res.rowcount)


def hq_destination():
    """HQ/company-report destination: DB 'HQ' row wins, else env HQ_WHATSAPP_TO."""
    return get_mappings().get("HQ") or HQ_WHATSAPP_TO or None


def _is_group(jid: str) -> bool:
    return bool(jid) and str(jid).endswith("@g.us")


def _phone(jid: str) -> str:
    return "".join(ch for ch in str(jid) if ch.isdigit() or ch == "+").lstrip("+")


def _bridge_headers():
    return {"x-bridge-token": BRIDGE_TOKEN} if BRIDGE_TOKEN else {}


# --------------------------------------------------------------------------- #
# Status / group creation (Baileys bridge: QR login happens in the bridge)
# --------------------------------------------------------------------------- #
def get_status() -> dict:
    if WHATSAPP_MODE == "baileys":
        try:
            r = requests.get(f"{BAILEYS_URL}/status", headers=_bridge_headers(), timeout=10)
            r.raise_for_status()
            return {"mode": "baileys", "connected": r.json().get("connected", False), "bridge": r.json()}
        except Exception as exc:
            return {"mode": "baileys", "connected": False, "error": str(exc),
                    "hint": "Start whatsapp-bridge and scan its QR (GET /qr on the bridge)."}
    if WHATSAPP_MODE == "cloud":
        return {"mode": "cloud", "configured": bool(META_ACCESS_TOKEN and META_PHONE_NUMBER_ID),
                "note": "Official API: individual recipients only, no groups."}
    if WHATSAPP_MODE == "twilio":
        return {"mode": "twilio", "configured": bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_WHATSAPP_FROM),
                "note": "PDF media requires PUBLIC_BASE_URL."}
    return {"mode": "disabled", "connected": False, "note": "Dry-run logging only."}


def create_store_group(store_id: str, subject: str = None, participants=None) -> str:
    """Create a WhatsApp group via the Baileys bridge, save mapping, return group JID."""
    if WHATSAPP_MODE != "baileys":
        raise RuntimeError(
            "Group creation requires WHATSAPP_MODE=baileys (QR bridge). The official "
            "Meta/Twilio APIs do not create or post to WhatsApp groups.")
    subject = subject or f"Store {store_id} - Daily Reports"
    r = requests.post(f"{BAILEYS_URL}/groups/create", headers=_bridge_headers(),
                      json={"subject": subject, "participants": participants or []}, timeout=60)
    r.raise_for_status()
    group_id = r.json().get("groupId") or r.json().get("id")
    if not group_id:
        raise RuntimeError(f"Bridge did not return a group id: {r.text}")
    upsert_mapping(store_id, group_id, subject)
    return group_id


# --------------------------------------------------------------------------- #
# Sending
# --------------------------------------------------------------------------- #
def _send_document_baileys(destination, pdf_path, caption):
    with open(pdf_path, "rb") as f:
        r = requests.post(
            f"{BAILEYS_URL}/send-document", headers=_bridge_headers(),
            data={"jid": destination, "caption": caption or ""},
            files={"file": (os.path.basename(str(pdf_path)), f, "application/pdf")}, timeout=120)
    r.raise_for_status()


def _send_text_baileys(destination, message):
    r = requests.post(f"{BAILEYS_URL}/send-text", headers=_bridge_headers(),
                      json={"jid": destination, "message": message}, timeout=60)
    r.raise_for_status()


def _meta_headers():
    return {"Authorization": f"Bearer {META_ACCESS_TOKEN}"}


def _send_document_cloud(destination, pdf_path, caption):
    if _is_group(destination):
        raise RuntimeError("Meta Cloud API cannot send to WhatsApp groups (@g.us). "
                           "Use WHATSAPP_MODE=baileys for group delivery, or map a phone number.")
    if not (META_ACCESS_TOKEN and META_PHONE_NUMBER_ID):
        raise RuntimeError("META_ACCESS_TOKEN / META_PHONE_NUMBER_ID are not configured.")
    base = f"https://graph.facebook.com/{META_API_VERSION}/{META_PHONE_NUMBER_ID}"
    with open(pdf_path, "rb") as f:
        up = requests.post(f"{base}/media", headers=_meta_headers(),
                           data={"messaging_product": "whatsapp", "type": "application/pdf"},
                           files={"file": (os.path.basename(str(pdf_path)), f, "application/pdf")},
                           timeout=120)
    up.raise_for_status()
    media_id = up.json()["id"]
    r = requests.post(f"{base}/messages", headers=_meta_headers(), json={
        "messaging_product": "whatsapp", "recipient_type": "individual",
        "to": _phone(destination),
        "type": "document",
        "document": {"id": media_id, "caption": caption or "", "filename": os.path.basename(str(pdf_path))},
    }, timeout=60)
    r.raise_for_status()


def _twilio_post(destination, body=None, media_url=None):
    if not (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_WHATSAPP_FROM):
        raise RuntimeError("TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN / TWILIO_WHATSAPP_FROM not configured.")
    if _is_group(destination):
        raise RuntimeError("Twilio WhatsApp API cannot send to WhatsApp groups (@g.us). "
                           "Use WHATSAPP_MODE=baileys for group delivery, or map a phone number.")
    data = {"From": TWILIO_WHATSAPP_FROM, "To": f"whatsapp:{_phone(destination)}"}
    if body:
        data["Body"] = body
    if media_url:
        data["MediaUrl"] = media_url
    r = requests.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json",
        auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN), data=data, timeout=60)
    r.raise_for_status()


def _public_url_for(pdf_path, kind, key):
    if not PUBLIC_BASE_URL:
        raise RuntimeError("Twilio mode needs PUBLIC_BASE_URL set to this API's public URL "
                           "so Twilio can fetch the PDF (it does not accept file uploads).")
    if kind == "store":
        return f"{PUBLIC_BASE_URL}/reports/stores/{key}"
    return f"{PUBLIC_BASE_URL}/reports/company"


def send_store_pdf(store_id: str, group_id: str, pdf_path, caption: str = None) -> dict:
    """Send ONLY store_id's own report PDF to its mapped destination."""
    if not group_id:
        raise ValueError(f"No WhatsApp destination mapped for store {store_id}")
    caption = caption or f"Store {store_id} daily analytics report"
    if WHATSAPP_MODE == "disabled":
        msg = f"[dry-run] would send {pdf_path} -> store {store_id} destination {group_id}"
        print(msg)
        return {"sent": False, "mode": "disabled", "detail": msg}
    if WHATSAPP_MODE == "baileys":
        _send_document_baileys(group_id, pdf_path, caption)
    elif WHATSAPP_MODE == "cloud":
        _send_document_cloud(group_id, pdf_path, caption)
    elif WHATSAPP_MODE == "twilio":
        url = _public_url_for(pdf_path, "store", store_id)
        _twilio_post(group_id, body=caption, media_url=url)
    else:
        raise ValueError(f"Unknown WHATSAPP_MODE={WHATSAPP_MODE!r}")
    return {"sent": True, "mode": WHATSAPP_MODE, "store_id": store_id, "destination": group_id}


def send_company_pdf(pdf_path=None, destination: str = None, caption: str = None) -> dict:
    """Send the company report ONLY to HQ. Never call this for a store."""
    pdf_path = pdf_path or (REPORTS / "company" / "company_report.pdf")
    destination = destination or hq_destination()
    if not destination:
        raise ValueError("No HQ destination configured (store_whatsapp_map 'HQ' row or HQ_WHATSAPP_TO).")
    caption = caption or "Company (all stores) analytics report - HQ only"
    if WHATSAPP_MODE == "disabled":
        msg = f"[dry-run] would send COMPANY report {pdf_path} -> HQ {destination}"
        print(msg)
        return {"sent": False, "mode": "disabled", "detail": msg}
    if WHATSAPP_MODE == "baileys":
        _send_document_baileys(destination, pdf_path, caption)
    elif WHATSAPP_MODE == "cloud":
        _send_document_cloud(destination, pdf_path, caption)
    elif WHATSAPP_MODE == "twilio":
        _twilio_post(destination, body=caption, media_url=_public_url_for(pdf_path, "company", "HQ"))
    else:
        raise ValueError(f"Unknown WHATSAPP_MODE={WHATSAPP_MODE!r}")
    return {"sent": True, "mode": WHATSAPP_MODE, "destination": destination}


def send_text(destination: str, message: str) -> dict:
    if not destination:
        raise ValueError("No destination given")
    if WHATSAPP_MODE == "disabled":
        msg = f"[dry-run] would send WhatsApp text -> {destination}: {message[:120]}"
        print(msg)
        return {"sent": False, "mode": "disabled", "detail": msg}
    if WHATSAPP_MODE == "baileys":
        _send_text_baileys(destination, message)
    elif WHATSAPP_MODE == "cloud":
        if _is_group(destination):
            raise RuntimeError("Meta Cloud API cannot send to WhatsApp groups (@g.us).")
        base = f"https://graph.facebook.com/{META_API_VERSION}/{META_PHONE_NUMBER_ID}"
        r = requests.post(f"{base}/messages", headers=_meta_headers(), json={
            "messaging_product": "whatsapp", "recipient_type": "individual",
            "to": _phone(destination), "type": "text", "text": {"body": message}}, timeout=60)
        r.raise_for_status()
    elif WHATSAPP_MODE == "twilio":
        _twilio_post(destination, body=message)
    else:
        raise ValueError(f"Unknown WHATSAPP_MODE={WHATSAPP_MODE!r}")
    return {"sent": True, "mode": WHATSAPP_MODE}
