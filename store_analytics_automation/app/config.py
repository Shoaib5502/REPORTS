"""Central configuration. Every setting can be overridden via environment / .env file.

Database: set DATABASE_URL to use PostgreSQL or MySQL, e.g.
  PostgreSQL : postgresql+psycopg://storeapp:storeapp@localhost:5432/storeanalytics
  MySQL      : mysql+pymysql://storeapp:storeapp@localhost:3306/storeanalytics
If DATABASE_URL is not set we fall back to a local SQLite file so the whole
pipeline runs end-to-end with zero infrastructure (demo / CI / laptop).
"""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parents[1]

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    f"sqlite:///{ROOT / 'store_analytics.db'}",
)

REPORTS = Path(os.getenv("REPORTS_DIR", ROOT / "reports"))
MODELS = ROOT / "models"

# Daily report schedule (APScheduler cron). Format HH:MM, 24h.
REPORT_TIME = os.getenv("REPORT_TIME", "20:00")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")

# Weekly automatic model fine-tuning (GridSearchCV) schedule.
TUNE_DAY = os.getenv("TUNE_DAY", "sun")          # mon..sun
TUNE_TIME = os.getenv("TUNE_TIME", "02:00")

# --- WhatsApp ---------------------------------------------------------------
# WHATSAPP_MODE: disabled | baileys | cloud | twilio
#   disabled : log what *would* be sent (safe default, used for demos/tests)
#   baileys  : unofficial WhatsApp-Web bridge in whatsapp-bridge/ (QR login,
#              can send to groups). Dedicated test number only - see README.
#   cloud    : official Meta Cloud API (individual numbers only, no groups)
#   twilio   : Twilio WhatsApp API (individual numbers; PDF via public URL)
WHATSAPP_MODE = os.getenv("WHATSAPP_MODE", "disabled").lower()
BAILEYS_URL = os.getenv("BAILEYS_URL", "http://127.0.0.1:3101")
BRIDGE_TOKEN = os.getenv("BRIDGE_TOKEN", "")

META_ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN", "")
META_PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID", "")
META_API_VERSION = os.getenv("META_API_VERSION", "v23.0")

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_WHATSAPP_FROM = os.getenv("TWILIO_WHATSAPP_FROM", "")  # e.g. whatsapp:+14155238886

# HQ destination for the company report (group JID for baileys, phone for cloud/twilio).
# Alternatively insert a row store_id='HQ' into store_whatsapp_map.
HQ_WHATSAPP_TO = os.getenv("HQ_WHATSAPP_TO", "")

# Public base URL of this API (needed by Twilio/Meta to fetch PDF media by link).
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")

# Optional shared-secret for mutating API endpoints (header X-API-Key).
API_TOKEN = os.getenv("API_TOKEN", "")
