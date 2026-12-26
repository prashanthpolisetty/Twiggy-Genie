import json
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
if os.getenv("APP_ENV", "local") == "local":
    load_dotenv(ROOT / ".local" / "database.env")
url = os.environ["DATABASE_URL"].replace("postgres://", "postgresql://", 1)
engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
PUBLIC = (
    os.getenv("PUBLIC_URL")
    or os.getenv("RENDER_EXTERNAL_URL")
    or "http://127.0.0.1:8000"
).rstrip("/")
PRODUCTION = os.getenv("APP_ENV", "local") != "local"


def query(db, sql, **kwargs):
    return db.execute(text(sql), kwargs)


def one(db, sql, **kwargs):
    r = query(db, sql, **kwargs).mappings().first()
    return dict(r) if r else None


def rows(db, sql, **kwargs):
    return [dict(r) for r in query(db, sql, **kwargs).mappings()]


def setup():
    config = Config()
    config.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    with engine.begin() as db:
        query(db, "select pg_advisory_xact_lock(17456402)")
        config.attributes["connection"] = db
        command.upgrade(config, "head")
        for table, expected in (("restaurants", 120), ("dishes", 3000)):
            if query(db, f"select count(*) from {table}").scalar() == expected:
                continue
            data = json.loads(
                (ROOT / "data" / f"{table}.json").read_text(encoding="utf8")
            )
            assert len(data) == len({r["id"] for r in data}) == expected
            sql = f"insert into {table} select * from jsonb_populate_recordset(null::{table},cast(:data as jsonb)) on conflict(id) do nothing"
            query(db, sql, data=json.dumps(data))


if __name__ == "__main__":
    setup()
