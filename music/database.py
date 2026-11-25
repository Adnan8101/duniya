import os
from datetime import datetime, timezone
from typing import Iterable, Optional

import aiosqlite

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS liked_songs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        url TEXT NOT NULL,
        duration INTEGER,
        thumbnail TEXT,
        author TEXT,
        added_at TEXT NOT NULL,
        UNIQUE (user_id, url)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_liked_songs_user ON liked_songs (user_id, id)",
    "CREATE TABLE IF NOT EXISTS music_preferences (user_id INTEGER PRIMARY KEY, source TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS music_247 (guild_id INTEGER PRIMARY KEY, text_id INTEGER NOT NULL, voice_id INTEGER NOT NULL)",
)
_SONG_COLUMNS = ("id", "title", "url", "duration", "thumbnail", "author", "added_at")

class MusicDatabase:
    def __init__(self, path: str = "db/music.db") -> None:
        self.path = path

    def _connect(self):
        return aiosqlite.connect(self.path)

    async def setup(self) -> None:
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        async with self._connect() as db:
            for statement in _SCHEMA:
                await db.execute(statement)
            await db.commit()

    async def liked(self, user_id: int) -> list:
        async with self._connect() as db:
            cursor = await db.execute(
                "SELECT id, title, url, duration, thumbnail, author, added_at FROM liked_songs WHERE user_id = ? ORDER BY id",
                (user_id,),
            )
            return [dict(zip(_SONG_COLUMNS, row)) for row in await cursor.fetchall()]

    async def like(self, user_id: int, song: dict) -> bool:
        added, _ = await self.like_many(user_id, [song])
        return added == 1

    async def like_many(self, user_id: int, songs: Iterable[dict]) -> tuple:
        added = already = 0
        now = datetime.now(timezone.utc).isoformat()
        async with self._connect() as db:
            for song in songs:
                cursor = await db.execute(
                    "INSERT OR IGNORE INTO liked_songs (user_id, title, url, duration, thumbnail, author, added_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (user_id, song["title"], song["url"], song.get("duration"), song.get("thumbnail"), song.get("author"), now),
                )
                if cursor.rowcount:
                    added += 1
                else:
                    already += 1
            await db.commit()
        return added, already

    async def unlike_positions(self, user_id: int, positions: Iterable[int]) -> list:
        songs = await self.liked(user_id)
        targets = [songs[p] for p in sorted(set(positions), reverse=True) if 0 <= p < len(songs)]
        if targets:
            async with self._connect() as db:
                await db.executemany("DELETE FROM liked_songs WHERE id = ?", [(song["id"],) for song in targets])
                await db.commit()
        return [song["title"] for song in targets]

    async def clear_liked(self, user_id: int) -> int:
        async with self._connect() as db:
            cursor = await db.execute("DELETE FROM liked_songs WHERE user_id = ?", (user_id,))
            await db.commit()
            return cursor.rowcount

    async def get_source(self, user_id: int) -> Optional[str]:
        async with self._connect() as db:
            cursor = await db.execute("SELECT source FROM music_preferences WHERE user_id = ?", (user_id,))
            row = await cursor.fetchone()
            return row[0] if row else None

    async def set_source(self, user_id: int, source: str) -> None:
        async with self._connect() as db:
            await db.execute("INSERT OR REPLACE INTO music_preferences (user_id, source) VALUES (?, ?)", (user_id, source))
            await db.commit()

    async def get_247(self, guild_id: int) -> Optional[dict]:
        async with self._connect() as db:
            cursor = await db.execute("SELECT text_id, voice_id FROM music_247 WHERE guild_id = ?", (guild_id,))
            row = await cursor.fetchone()
            return {"guild_id": guild_id, "text_id": row[0], "voice_id": row[1]} if row else None

    async def set_247(self, guild_id: int, text_id: int, voice_id: int) -> None:
        async with self._connect() as db:
            await db.execute(
                "INSERT OR REPLACE INTO music_247 (guild_id, text_id, voice_id) VALUES (?, ?, ?)",
                (guild_id, text_id, voice_id),
            )
            await db.commit()

    async def delete_247(self, guild_id: int) -> None:
        async with self._connect() as db:
            await db.execute("DELETE FROM music_247 WHERE guild_id = ?", (guild_id,))
            await db.commit()

    async def all_247(self) -> list:
        async with self._connect() as db:
            cursor = await db.execute("SELECT guild_id, text_id, voice_id FROM music_247")
            return [{"guild_id": g, "text_id": t, "voice_id": v} for g, t, v in await cursor.fetchall()]
