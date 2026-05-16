# Supabase Integration Checklist

This document explains how to connect your existing Supabase database to this project and safely align your schema with the application models.

Important: Always backup/export your Supabase database before making schema changes. Use the SQL Editor in Supabase to run statements or `pg_dump`/`pg_restore` locally.

1) Configure the project to point at your Supabase DB

- Update `backend/.env` `DATABASE_URL` to your Supabase connection string. Example (already present in repo):

```
DATABASE_URL=postgresql+asyncpg://<user>:<password>@<host>:5432/postgres?ssl=require
```

- Ensure `GOOGLE_*` env vars are set if you use OAuth.

2) Backup your Supabase database

- From Supabase UI: Project → Settings → Database → Backups or use the SQL editor to `pg_dump` from a trusted host.

3) Inspect current schema vs models

- Run the helper script from the `backend` folder:

```powershell
cd backend
python scripts/check_schema.py
```

- The script prints tables/columns missing or with type mismatches and suggests `ALTER TABLE` statements for common uuid↔varchar differences.

4) Apply ALTER statements carefully

- If the script suggests converting `thread_id` from `varchar` to `uuid`, run something like:

```sql
ALTER TABLE threads ALTER COLUMN id TYPE UUID USING id::uuid;
ALTER TABLE chat_messages ALTER COLUMN thread_id TYPE UUID USING thread_id::uuid;
```

- If your data contains non-UUID strings, the `::uuid` conversion will fail; fix or remove invalid rows first.

5) Restart backend and verify

- After applying changes, restart the backend and confirm `/health` and the login flows work.

6) Optional - Migrations

- For production workflows, add Alembic or another migration system to codify schema changes.

If you'd like, I can:
- Run the schema check script here (it needs DB access), or
- Generate a curated set of ALTER statements based on typical mismatches I observed earlier (UUID vs varchar). Tell me which you prefer.
