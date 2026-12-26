import aiosqlite
import asyncio

WHITELIST_COLUMNS = (
    "ban", "kick", "prune", "botadd", "serverup", "memup", "chcr", "chdl",
    "chup", "rlcr", "rlup", "rldl", "meneve", "mngweb", "mngstemo",
)

_lock = asyncio.Lock()

async def ensure_schema():
    """Create the antinuke tables, or add the columns an older version left out. Safe to run repeatedly."""
    async with _lock:
        async with aiosqlite.connect("db/anti.db", timeout=30) as db:
            await db.execute("CREATE TABLE IF NOT EXISTS antinuke (guild_id INTEGER PRIMARY KEY, status BOOLEAN)")
            await db.execute('''
                CREATE TABLE IF NOT EXISTS limit_settings (
                    guild_id INTEGER,
                    action_type TEXT,
                    action_limit INTEGER,
                    time_window INTEGER,
                    PRIMARY KEY (guild_id, action_type)
                )
            ''')
            await db.execute("CREATE TABLE IF NOT EXISTS extraowners (guild_id INTEGER PRIMARY KEY, owner_id INTEGER)")
            await db.execute(f'''
                CREATE TABLE IF NOT EXISTS whitelisted_users (
                    guild_id INTEGER,
                    user_id INTEGER,
                    {", ".join(f"{column} BOOLEAN DEFAULT 0" for column in WHITELIST_COLUMNS)},
                    PRIMARY KEY (guild_id, user_id)
                )
            ''')
            async with db.execute("PRAGMA table_info(whitelisted_users)") as cursor:
                existing_columns = {row[1] for row in await cursor.fetchall()}
            for column in WHITELIST_COLUMNS:
                if column not in existing_columns:
                    await db.execute(f"ALTER TABLE whitelisted_users ADD COLUMN {column} BOOLEAN DEFAULT 0")
            await db.commit()
