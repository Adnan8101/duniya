import aiosqlite
import asyncio


async def migrate_whitelist_table():
    try:
        async with aiosqlite.connect("db/anti.db") as db:
            cursor = await db.execute("PRAGMA table_info(whitelisted_users)")
            existing_columns = [row[1] for row in await cursor.fetchall()]
            columns_to_add = [
                ("rlcr", "BOOLEAN DEFAULT 0"),
                ("rldl", "BOOLEAN DEFAULT 0"),
                ("rlup", "BOOLEAN DEFAULT 0"),
                ("mngweb", "BOOLEAN DEFAULT 0"),
                ("prune", "BOOLEAN DEFAULT 0"),
            ]
            for column_name, column_def in columns_to_add:
                if column_name not in existing_columns:
                    try:
                        await db.execute(f"ALTER TABLE whitelisted_users ADD COLUMN {column_name} {column_def}")
                    except Exception:
                        pass
            await db.commit()
    except Exception:
        pass
