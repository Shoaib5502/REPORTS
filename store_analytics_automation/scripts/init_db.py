"""Create all tables/indexes. Idempotent.

  python scripts/init_db.py
Uses SQLAlchemy metadata (works for PostgreSQL/MySQL/SQLite via DATABASE_URL).
For PostgreSQL you may alternatively apply sql/schema.sql with psql.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


from app.db import engine, init_db

if __name__ == "__main__":
    init_db()
    print(f"Database schema created ({engine.url}).")
