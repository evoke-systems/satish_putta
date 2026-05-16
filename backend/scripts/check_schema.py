"""
Check DB schema against SQLAlchemy models and print ALTER statements for type mismatches.

Usage (from repo root):
    cd backend
    python scripts/check_schema.py

This script connects to the DATABASE_URL from app.core.config.settings. It uses a synchronous SQLAlchemy inspector
by converting an asyncpg URL (postgresql+asyncpg://...) to a sync URL (postgresql://...).

It prints differences and suggested SQL to run on your Supabase database. Review and run those statements in Supabase SQL editor or psql.
"""
import sys
from urllib.parse import urlparse

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from app.core.config import settings
from app.db.session import Base
from sqlalchemy import Table


def sync_url(async_url: str) -> str:
    # Convert postgresql+asyncpg://... to postgresql://... for sync engine
    s = async_url.replace("+asyncpg", "")
    # Some async URLs include `?ssl=require` which psycopg2 does not accept; use sslmode=require instead
    if s.endswith("?ssl=require"):
        s = s.replace("?ssl=require", "?sslmode=require")
    s = s.replace("&ssl=require", "&sslmode=require")
    return s


def main():
    db_url = settings.DATABASE_URL
    if not db_url:
        print("DATABASE_URL not set in settings.")
        sys.exit(1)

    s_url = sync_url(db_url)
    print(f"Connecting to DB (sync) at: {s_url}")

    try:
        engine: Engine = create_engine(s_url)
        inspector = inspect(engine)
    except Exception as e:
        print("Failed to connect to database:", e)
        sys.exit(1)

    # iterate tables present in metadata
    metadata = Base.metadata
    print("Inspecting models:")
    for table in metadata.sorted_tables:
        tname = table.name
        print(f"\nTable: {tname}")
        try:
            db_cols = {col['name']: col for col in inspector.get_columns(tname)}
        except Exception as e:
            print(f"  - Table not found in DB: {tname} (exception: {e})")
            continue

        # compare each model column
        for col in table.columns:
            cname = col.name
            model_type = str(col.type)
            dbcol = db_cols.get(cname)
            if not dbcol:
                print(f"  - Column missing in DB: {cname} ({model_type})")
                continue
            db_type = str(dbcol['type'])
            if model_type.lower() not in db_type.lower() and db_type.lower() not in model_type.lower():
                print(f"  - Type mismatch for {cname}: model={model_type} db={db_type}")
                # suggest ALTER for common uuid vs varchar
                if 'uuid' in model_type.lower() and ('character varying' in db_type.lower() or 'varchar' in db_type.lower() or 'text' in db_type.lower()):
                    print(f"      SUGGESTED: ALTER TABLE {tname} ALTER COLUMN {cname} TYPE UUID USING {cname}::uuid;")
                elif ('character varying' in model_type.lower() or 'varchar' in model_type.lower()) and 'uuid' in db_type.lower():
                    print(f"      SUGGESTED: ALTER TABLE {tname} ALTER COLUMN {cname} TYPE VARCHAR(255);")
                else:
                    print("      No automatic suggestion available; review manually.")

    print('\nDone. Review suggested SQL carefully and backup your database before applying changes.')


if __name__ == '__main__':
    main()
