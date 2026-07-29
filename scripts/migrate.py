from __future__ import annotations

import asyncio
import glob
import os
from urllib.parse import urlparse

import asyncpg


def _admin_database_url(database_url: str) -> tuple[str, str]:
    parsed = urlparse(database_url)
    database_name = parsed.path.lstrip("/") or "defaultdb"
    admin_path = parsed._replace(path="/defaultdb").geturl()
    return admin_path, database_name


async def ensure_database(database_url: str) -> None:
    admin_url, database_name = _admin_database_url(database_url)
    if database_name == "defaultdb":
        return
    conn = await asyncpg.connect(admin_url)
    try:
        await conn.execute(f'CREATE DATABASE IF NOT EXISTS "{database_name}"')
    finally:
        await conn.close()


async def run_migrations(database_url: str, migrations_dir: str) -> None:
    await ensure_database(database_url)
    conn = await asyncpg.connect(database_url)
    try:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename STRING PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        files = sorted(glob.glob(os.path.join(migrations_dir, "*.sql")))
        for path in files:
            filename = os.path.basename(path)
            applied = await conn.fetchval(
                "SELECT 1 FROM schema_migrations WHERE filename = $1",
                filename,
            )
            if applied:
                continue
            with open(path, encoding="utf-8") as handle:
                sql = handle.read()
            async with conn.transaction():
                await conn.execute(sql)
                await conn.execute(
                    "INSERT INTO schema_migrations (filename) VALUES ($1)",
                    filename,
                )
            print(f"applied {filename}")
    finally:
        await conn.close()


def main() -> None:
    database_url = os.environ.get(
        "DATABASE_URL",
        "postgresql://root@localhost:26257/catalog?sslmode=disable",
    )
    migrations_dir = os.environ.get("MIGRATIONS_DIR", "migrations")
    asyncio.run(run_migrations(database_url, migrations_dir))


if __name__ == "__main__":
    main()
