import aiosqlite
import os

class AdminLockDB:
    def __init__(self, db_path="db/adminlock.db"):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)

    async def init_db(self):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("CREATE TABLE IF NOT EXISTS adminlock_state (id INTEGER PRIMARY KEY CHECK (id = 1), is_locked INTEGER DEFAULT 0)")
            await db.execute("INSERT OR IGNORE INTO adminlock_state (id, is_locked) VALUES (1, 0)")
            await db.commit()

    async def is_locked(self) -> bool:
        await self.init_db()
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute("SELECT is_locked FROM adminlock_state WHERE id = 1") as cursor:
                row = await cursor.fetchone()
                return bool(row[0]) if row else False

    async def set_locked(self, locked: bool):
        await self.init_db()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("UPDATE adminlock_state SET is_locked = ? WHERE id = 1", (1 if locked else 0,))
            await db.commit()

    async def toggle_lock(self) -> bool:
        current_state = await self.is_locked()
        new_state = not current_state
        await self.set_locked(new_state)
        return new_state

adminlock_db = AdminLockDB()
