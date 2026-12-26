import aiosqlite
import asyncio
import random
import os

class Database:
    _instances = {}

    def __new__(cls, db_path="db/anti.db"):
        if db_path not in cls._instances:
            cls._instances[db_path] = super(Database, cls).__new__(cls)
            cls._instances[db_path]._initialized = False
        return cls._instances[db_path]

    def __init__(self, db_path="db/anti.db"):
        if self._initialized:
            return
        self.db_path = db_path
        self.db = None
        self._lock = asyncio.Lock()
        self._initialized = True
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)

    async def connect(self, timeout=30):
        async with self._lock:
            if self.db is None:
                self.db = await aiosqlite.connect(self.db_path, timeout=timeout)
                try:
                    await self.db.execute("PRAGMA journal_mode=WAL;")
                    await self.db.commit()
                except aiosqlite.OperationalError as e:
                    # Another connection is using the file right now. WAL is only an optimisation
                    # and is stored in the file, so a later start will turn it on.
                    if "locked" not in str(e).lower():
                        raise
        return self.db

    async def ensure_connection(self):
        if self.db is None:
            await self.connect()
        try:
            await self.db.execute("SELECT 1;")
        except (aiosqlite.ProgrammingError, aiosqlite.OperationalError, Exception):
            try:
                await self.db.close()
            except Exception:
                pass
            self.db = None
            await self.connect()
        return self.db

    async def execute_with_retries(self, func, retries=5, delay=1):
        for attempt in range(retries):
            try:
                return await func()
            except aiosqlite.OperationalError as e:
                if "database is locked" in str(e).lower():
                    sleep_time = delay * (2 ** attempt) + random.uniform(0, 1)
                    await asyncio.sleep(sleep_time)
                else:
                    raise
        raise Exception("Max retries reached.")

    async def close(self):
        async with self._lock:
            if self.db is not None:
                await self.db.close()
                self.db = None
