from sqlalchemy import create_engine, text
from app.config import DATABASE_URL
engine = create_engine(DATABASE_URL, pool_pre_ping=True, future=True)
def read_sql(query, params=None):
    import pandas as pd
    with engine.connect() as conn:
        return pd.read_sql(text(query), conn, params=params or {})
