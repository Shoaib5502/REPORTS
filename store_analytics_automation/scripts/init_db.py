from pathlib import Path
from app.db import engine
sql=(Path(__file__).resolve().parents[1]/"sql/schema.sql").read_text()
with engine.begin() as conn:
    for statement in sql.split(";"):
        if statement.strip(): conn.exec_driver_sql(statement)
print("Database schema created.")
