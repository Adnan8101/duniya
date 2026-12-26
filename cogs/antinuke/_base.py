import discord
from discord.ext import commands
import aiosqlite
import asyncio
import time
from utils.logger import logger

# Seconds. Long enough to cover one attack, short enough that an unbanned member starts clean.
BAN_MEMORY = 30
ATTACK_MEMORY = 60

_settings = {}      # guild_id -> GuildSettings
_generation = 0     # bumped on every change, so a load that was already running is not cached
_load_lock = asyncio.Lock()

# Shared by all antinuke cogs: key -> (time, value)
_handled_attackers = {}
_attacker_items = {}
_access_warnings = {}


class GuildSettings:
    def __init__(self, enabled: bool = False, extra_owners=(), whitelist=None):
        self.enabled = enabled
        self.extra_owners = set(extra_owners)
        self.whitelist = whitelist or {}

    def allows(self, user_id: int, column: str) -> bool:
        return user_id in self.extra_owners or column in self.whitelist.get(user_id, ())


def invalidate_settings(guild_id: int) -> None:
    """Call after every write to antinuke, extraowners, whitelisted_users or guild_blacklist."""
    global _generation
    _generation += 1
    _settings.pop(guild_id, None)


async def _load_settings(guild_id: int) -> GuildSettings:
    try:
        async with aiosqlite.connect("db/block.db") as db:
            async with db.execute("SELECT 1 FROM guild_blacklist WHERE guild_id = ?", (guild_id,)) as c:
                if await c.fetchone():
                    return GuildSettings()
    except aiosqlite.OperationalError as e:
        if "no such table" not in str(e):
            raise
    async with aiosqlite.connect("db/anti.db") as db:
        async with db.execute("SELECT status FROM antinuke WHERE guild_id = ?", (guild_id,)) as c:
            row = await c.fetchone()
        if not row or not row[0]:
            return GuildSettings()
        async with db.execute("SELECT owner_id FROM extraowners WHERE guild_id = ?", (guild_id,)) as c:
            extra_owners = [r[0] for r in await c.fetchall()]
        async with db.execute("SELECT * FROM whitelisted_users WHERE guild_id = ?", (guild_id,)) as c:
            columns = [d[0] for d in c.description]
            whitelist = {}
            for r in await c.fetchall():
                values = dict(zip(columns, r))
                whitelist[values["user_id"]] = {name for name, value in values.items() if value and name not in ("guild_id", "user_id")}
    return GuildSettings(True, extra_owners, whitelist)


async def get_settings(guild_id: int) -> GuildSettings:
    settings = _settings.get(guild_id)
    if settings is not None:
        return settings
    async with _load_lock:
        settings = _settings.get(guild_id)
        if settings is None:
            generation = _generation
            settings = await _load_settings(guild_id)
            if generation == _generation:
                _settings[guild_id] = settings
        return settings


def remember(store: dict, key, value, max_age: int = ATTACK_MEMORY) -> None:
    now = time.monotonic()
    for old in [k for k, (added, _) in store.items() if now - added > max_age]:
        del store[old]
    store[key] = (now, value)


def recall(store: dict, key, max_age: int = ATTACK_MEMORY):
    added, value = store.get(key, (None, None))
    return value if added is not None and time.monotonic() - added <= max_age else None


class AntiNukeBase(commands.Cog):
    """
    Every audit log entry names one action and who did it, so each action is judged on its own,
    however fast they arrive. Subclasses list the actions they cover and undo them in ``recover``.
    """

    actions = {}  # discord.AuditLogAction -> (whitelist column, reason)

    def __init__(self, bot):
        self.bot = bot
        self._originals = {}

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry):
        if entry.action not in self.actions:
            return
        if not await self.is_violation(entry, self.column_for(entry)) or not await self.applies(entry):
            return
        reason = f"{self.actions[entry.action][1]} | Unwhitelisted User"
        await self.ban_executor(entry.guild, entry.user_id, reason)
        try:
            await self.recover(entry, reason)
        except discord.NotFound:
            pass
        except discord.HTTPException as e:
            logger.warning("ANTINUKE", f"{type(self).__name__}: could not undo {entry.action.name} in {entry.guild.name} ({entry.guild.id}): {e}")

    def column_for(self, entry: discord.AuditLogEntry) -> str:
        return self.actions[entry.action][0]

    async def applies(self, entry: discord.AuditLogEntry) -> bool:
        """Lets a subclass skip entries that are not an attack."""
        return True

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        """Undo the action. Runs for every entry, also after the attacker is banned."""

    async def is_exempt(self, guild: discord.Guild, user_id: int | None, column: str) -> bool:
        if user_id is None or user_id in (guild.owner_id, self.bot.user.id):
            return True
        settings = await get_settings(guild.id)
        return not settings.enabled or settings.allows(user_id, column)

    async def is_violation(self, entry: discord.AuditLogEntry, column: str) -> bool:
        return not await self.is_exempt(entry.guild, entry.user_id, column)

    async def ban_executor(self, guild: discord.Guild, user_id: int, reason: str, retries: int = 3) -> bool:
        """Ban an attacker once, although several of their actions are handled at the same time."""
        key = (guild.id, user_id)
        if recall(_handled_attackers, key, BAN_MEMORY):
            return True
        remember(_handled_attackers, key, True, BAN_MEMORY)
        for attempt in range(retries):
            try:
                await guild.ban(discord.Object(id=user_id), reason=reason)
                logger.info("ANTINUKE", f"Banned {user_id} in {guild.name} ({guild.id}): {reason}")
                return True
            except discord.NotFound:
                return True
            except discord.Forbidden:
                logger.warning("ANTINUKE", f"Could not ban {user_id} in {guild.name} ({guild.id}) for '{reason}': I need Ban Members and a role above theirs")
                return False
            except discord.HTTPException as e:
                logger.warning("ANTINUKE", f"Ban of {user_id} in {guild.name} ({guild.id}) failed, attempt {attempt + 1}/{retries}: {e}")
                await asyncio.sleep(1)
        _handled_attackers.pop(key, None)  # let their next action try again
        return False

    async def warn_missing_access(self, guild: discord.Guild) -> None:
        """Without View Audit Log, Discord sends no entries at all, so say why nothing happens."""
        if not guild.me or guild.me.guild_permissions.view_audit_log or recall(_access_warnings, guild.id, 3600):
            return
        if (await get_settings(guild.id)).enabled:
            remember(_access_warnings, guild.id, True, 3600)
            logger.warning("ANTINUKE", f"Antinuke cannot protect {guild.name} ({guild.id}): I am missing View Audit Log")

    async def wait_for(self, getter, seconds: float = 5):
        """The matching gateway event can arrive shortly before or after the audit log entry."""
        for _ in range(max(1, int(seconds * 10))):
            value = getter()
            if value is not None:
                return value
            await asyncio.sleep(0.1)
        return None

    def original_values(self, entry: discord.AuditLogEntry, values: dict, extra_id: int | None = None) -> dict:
        """The values from before this member's first change, in case they changed the same thing repeatedly."""
        key = (entry.guild.id, entry.user_id, entry.target.id, extra_id)
        original = {**values, **(recall(self._originals, key) or {})}
        remember(self._originals, key, original)
        return original

    def mark_attacker_item(self, item_id: int) -> None:
        remember(_attacker_items, item_id, True)

    def is_attacker_item(self, item_id: int) -> bool:
        """True for channels and roles an attacker made: deleting those must not bring them back."""
        return bool(recall(_attacker_items, item_id))
