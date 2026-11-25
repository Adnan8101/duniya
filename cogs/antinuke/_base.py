import discord
from discord.ext import commands
import aiosqlite
import asyncio
import datetime

class AntiNukeBase(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.event_limits = {}
        self.cooldowns = {}

    def can_fetch_audit(self, guild_id: int, event_name: str, max_requests: int = 5, interval: int = 10, cooldown_duration: int = 300) -> bool:
        now = datetime.datetime.now()
        self.event_limits.setdefault(guild_id, {}).setdefault(event_name, [])
        timestamps = [t for t in self.event_limits[guild_id][event_name] if (now - t).total_seconds() <= interval]
        timestamps.append(now)
        self.event_limits[guild_id][event_name] = timestamps
        if guild_id in self.cooldowns and event_name in self.cooldowns[guild_id]:
            if (now - self.cooldowns[guild_id][event_name]).total_seconds() < cooldown_duration:
                return False
            del self.cooldowns[guild_id][event_name]
        if len(timestamps) > max_requests:
            self.cooldowns.setdefault(guild_id, {})[event_name] = now
            return False
        return True

    async def is_blacklisted_guild(self, guild_id: int) -> bool:
        async with aiosqlite.connect("db/block.db") as db:
            async with db.execute("SELECT 1 FROM guild_blacklist WHERE guild_id = ?", (str(guild_id),)) as c:
                return await c.fetchone() is not None

    async def is_antinuke_enabled(self, guild_id: int) -> bool:
        async with aiosqlite.connect("db/anti.db") as db:
            async with db.execute("SELECT status FROM antinuke WHERE guild_id = ?", (guild_id,)) as c:
                row = await c.fetchone()
                return bool(row and row[0])

    async def is_whitelisted(self, guild_id: int, user_id: int, column: str) -> bool:
        async with aiosqlite.connect("db/anti.db") as db:
            async with db.execute("SELECT owner_id FROM extraowners WHERE guild_id = ? AND owner_id = ?", (guild_id, user_id)) as c:
                if await c.fetchone():
                    return True
            async with db.execute(f"SELECT {column} FROM whitelisted_users WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)) as c:
                row = await c.fetchone()
                return bool(row and row[0])

    async def fetch_audit_logs(self, guild: discord.Guild, action: discord.AuditLogAction, target_id: int | None = None, max_age: int = 3600):
        if not guild.me or not guild.me.guild_permissions.view_audit_log:
            return None
        try:
            async for entry in guild.audit_logs(action=action, limit=1):
                if (discord.utils.utcnow() - entry.created_at).total_seconds() > max_age:
                    return None
                if target_id is not None and getattr(entry.target, "id", None) != target_id:
                    return None
                return entry
        except Exception:
            return None
        return None

    async def get_unwhitelisted_entry(self, guild: discord.Guild, action: discord.AuditLogAction, column: str, event_name: str, target_id: int | None = None, max_requests: int = 5, interval: int = 10, cooldown_duration: int = 300, max_age: int = 3600):
        if await self.is_blacklisted_guild(guild.id) or not await self.is_antinuke_enabled(guild.id):
            return None
        if not self.can_fetch_audit(guild.id, event_name, max_requests, interval, cooldown_duration):
            return None
        entry = await self.fetch_audit_logs(guild, action, target_id=target_id, max_age=max_age)
        if not entry or not entry.user:
            return None
        if entry.user.id in (guild.owner_id, self.bot.user.id):
            return None
        if await self.is_whitelisted(guild.id, entry.user.id, column):
            return None
        return entry

    async def ban_executor(self, guild: discord.Guild, user: discord.abc.Snowflake, reason: str, retries: int = 3) -> bool:
        for _ in range(retries):
            try:
                await guild.ban(user, reason=reason)
                return True
            except discord.Forbidden:
                return False
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.response.headers.get("Retry-After")
                    await asyncio.sleep(float(retry_after) if retry_after else 1)
                else:
                    await asyncio.sleep(1)
            except Exception:
                return False
        return False
