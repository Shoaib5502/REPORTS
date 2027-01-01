import os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()
ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://storeapp:storeapp@localhost:5432/storeanalytics")
REPORTS = ROOT / "reports"
MODELS = ROOT / "models"
REPORT_TIME = os.getenv("REPORT_TIME", "20:00")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")
WHATSAPP_MODE = os.getenv("WHATSAPP_MODE", "disabled").lower()
BAILEYS_URL = os.getenv("BAILEYS_URL", "http://127.0.0.1:3101")
META_ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN", "")
META_PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID", "")
META_API_VERSION = os.getenv("META_API_VERSION", "v23.0")
HQ_WHATSAPP_TO = os.getenv("HQ_WHATSAPP_TO", "")
