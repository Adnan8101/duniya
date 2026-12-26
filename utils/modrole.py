"""
Modrole engine: role-based command permissions that work independently of a
member's own Discord permissions.

How it fits together
--------------------
* Every command gated by ``commands.has_permissions`` / ``commands.has_guild_permissions``
  is auto-registered as a grantable permission when it is added to the bot
  (see ``Bot.add_command`` in core/bot.py). Its native permission check is wrapped so that:

    - members who already have the Discord permissions behave exactly as before;
    - members who lack them are allowed only if one of their roles is a configured
      Modrole with that command enabled, and they are within the action limits.

* All other checks (``bot_has_permissions``, blacklist, ignore, top-check,
  in-command hierarchy checks) are untouched, and every action is performed with
  the bot's own permissions, so Discord's restrictions still apply.

* Action limits are consumed in the bot-wide ``before_invoke`` hook (after argument
  parsing and cooldowns), *not* in the check itself, because help menus call
  ``can_run`` to filter commands. A consumed action is refunded if the command errors.

Adding new commands
-------------------
Nothing to do: decorate the command with ``@commands.has_permissions(...)`` as usual
and it shows up in ``modrole edit``. Use ``@modrole_exempt`` to keep a command out of
the system, or add its root name to ``PROTECTED_ROOTS`` to make it never grantable.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

import aiosqlite
import discord
from discord.ext import commands

__all__ = (
    "modrole",
    "modrole_exempt",
    "role_assign_error",
    "ModroleLimitReached",
    "ModroleAccessDenied",
    "PermissionEntry",
    "Limit",
    "RoleConfig",
    "parse_duration",
    "format_duration",
    "MAX_MODROLES_PER_GUILD",
    "MIN_WINDOW",
    "MAX_WINDOW",
    "MAX_ACTIONS",
)

DB_PATH = "db/modrole.db"

MAX_MODROLES_PER_GUILD = 25          # one select menu's worth
MIN_WINDOW = 10                      # seconds
MAX_WINDOW = 7 * 24 * 3600           # 7 days; also the action-log retention
MAX_ACTIONS = 1000

# Root command names that can never be granted through a Modrole, even if they use
# has_permissions. These control the bot's own security model; granting them would
# let a moderator weaken antinuke or escalate their own access.
PROTECTED_ROOTS: Set[str] = {
    "modrole",
    "antinuke", "anti",
    "whitelist", "unwhitelist", "whitelisted", "whitelistreset",
    "extraowner",
    "nightmode",
    "topcheck",
}

_PERMISSION_CHECK_QUALNAMES = (
    "has_permissions.<locals>.predicate",
    "has_guild_permissions.<locals>.predicate",
)


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #

class ModroleLimitReached(commands.CheckFailure):
    """Raised when a Modrole member has used up their action limit for a command."""

    def __init__(self, command: str, limit: "Limit", retry_after: float):
        self.command_name = command
        self.limit = limit
        self.retry_after = max(0.0, retry_after)
        super().__init__(
            f"Modrole action limit reached for {command}: "
            f"{limit.max_actions} per {format_duration(limit.window)}."
        )


class ModroleAccessDenied(commands.CheckFailure):
    """Raised when someone who isn't allowed to manage Modroles runs a modrole command."""


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Limit:
    max_actions: int
    window: int  # seconds

    def describe(self) -> str:
        return f"{self.max_actions} per {format_duration(self.window)}"


@dataclass
class RoleConfig:
    role_id: int
    permissions: Set[str] = field(default_factory=set)
    emojis: Dict[str, str] = field(default_factory=dict)
    limits: Dict[str, Limit] = field(default_factory=dict)

    def copy(self) -> "RoleConfig":
        return RoleConfig(self.role_id, set(self.permissions), dict(self.emojis), dict(self.limits))


@dataclass(frozen=True)
class PermissionEntry:
    key: str                       # command qualified name, e.g. "ban" or "clear user"
    description: str
    discord_perms: Tuple[str, ...]  # the native permissions that normally gate it
    explicit_category: Optional[str] = None
    command: Optional[commands.Command] = field(default=None, compare=False, repr=False)

    @property
    def category(self) -> str:
        # Resolved lazily: discord.py assigns ``command.cog`` to subcommands only after
        # their parent group has been added to the bot (i.e. after instrumentation).
        if self.explicit_category:
            return self.explicit_category
        if self.command is not None:
            return _command_category(self.command)
        return "Uncategorized"

    @property
    def native_label(self) -> str:
        if not self.discord_perms:
            return "—"
        return ", ".join(p.replace("_", " ").replace("guild", "server").title() for p in self.discord_perms)


@dataclass
class Grant:
    """A successful modrole authorization for one invocation."""
    guild_id: int
    user_id: int
    command: str
    role_id: int
    action_id: Optional[int] = None  # set once the action is recorded


# --------------------------------------------------------------------------- #
# Duration helpers
# --------------------------------------------------------------------------- #

_DURATION_RE = re.compile(r"(\d+)\s*(d|h|m|s)", re.IGNORECASE)
_UNIT_SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text: str) -> int:
    """Parse '10m', '1h30m', '45s', '2d' into seconds. Raises ValueError."""
    cleaned = (text or "").strip().lower().replace(" ", "")
    if not cleaned:
        raise ValueError("Time window is required.")
    pos = 0
    total = 0
    for match in _DURATION_RE.finditer(cleaned):
        if match.start() != pos:
            break
        total += int(match.group(1)) * _UNIT_SECONDS[match.group(2).lower()]
        pos = match.end()
    if pos != len(cleaned) or total == 0:
        raise ValueError("Use a duration like `30s`, `10m`, `1h` or `1h30m`.")
    if total < MIN_WINDOW:
        raise ValueError(f"Time window must be at least {format_duration(MIN_WINDOW)}.")
    if total > MAX_WINDOW:
        raise ValueError(f"Time window can be at most {format_duration(MAX_WINDOW)}.")
    return total


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds <= 0:
        return "0s"
    parts = []
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if seconds >= size:
            amount, seconds = divmod(seconds, size)
            parts.append(f"{amount}{unit}")
    return "".join(parts)


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #

def modrole_exempt(func: Callable) -> Callable:
    """Keep a command out of the Modrole system (place below the command decorator)."""
    func.__modrole_exempt__ = True
    return func


def _command_category(command: commands.Command) -> str:
    cog = command.cog
    root = command
    while cog is None and root.parent is not None:
        root = root.parent
        cog = root.cog
    if cog is None:
        return "Uncategorized"
    module = type(cog).__module__ or ""
    if module.startswith("cogs.moderation"):
        return "Moderation"
    name = getattr(cog, "qualified_name", None) or type(cog).__name__
    return {
        "AdvancedTicketSystem": "Tickets",
        "TrackingCog": "Tracking",
        "Global": "Nicknames",
        "GuildProfile": "Server Profile",
        "Invcrole": "VC Roles",
        "NotifCommands": "Notifications",
    }.get(name, name)


def role_assign_error(author: discord.Member, role: discord.Role) -> Optional[str]:
    """Why ``author`` may not configure ``role`` to be handed out by the bot, or None if they may."""
    guild = role.guild
    if role.is_default() or role.managed:
        return f"{role.mention} is managed by Discord or an integration and can't be handed out."
    if role >= guild.me.top_role:
        return f"{role.mention} is not below my top role, so I can't hand it out."
    if author.id != guild.owner_id and role >= author.top_role:
        return f"{role.mention} is not below your own top role, so you can't configure it."
    return None


class PermissionRegistry:
    """All grantable permissions, keyed by command qualified name."""

    def __init__(self) -> None:
        self._entries: Dict[str, PermissionEntry] = {}

    def register(self, key: str, *, category: Optional[str] = None, description: str = "",
                 discord_perms: Iterable[str] = (), command: Optional[commands.Command] = None) -> Optional[PermissionEntry]:
        """
        Register a grantable permission. Called automatically for every command gated by
        has_permissions/has_guild_permissions; can also be called directly by extensions.
        """
        key = key.strip().lower()
        if not key or self.is_protected(key):
            return None
        entry = PermissionEntry(key, (description or "").strip()[:100], tuple(discord_perms), category, command)
        self._entries[key] = entry
        return entry

    def unregister(self, key: str) -> None:
        self._entries.pop(key.strip().lower(), None)

    @staticmethod
    def is_protected(key: str) -> bool:
        return key.split(" ", 1)[0].lower() in PROTECTED_ROOTS

    def get(self, key: str) -> Optional[PermissionEntry]:
        return self._entries.get(key)

    def __contains__(self, key: str) -> bool:
        return key in self._entries

    def entries(self) -> List[PermissionEntry]:
        return sorted(self._entries.values(), key=lambda e: (e.category.lower(), e.key))

    def categories(self) -> List[str]:
        return sorted({e.category for e in self._entries.values()}, key=str.lower)

    def in_category(self, category: str) -> List[PermissionEntry]:
        return [e for e in self.entries() if e.category == category]


# --------------------------------------------------------------------------- #
# Persistence
# --------------------------------------------------------------------------- #

_SCHEMA = """
CREATE TABLE IF NOT EXISTS modroles (
    guild_id INTEGER NOT NULL,
    role_id  INTEGER NOT NULL,
    added_by INTEGER,
    added_at REAL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS modrole_permissions (
    guild_id INTEGER NOT NULL,
    role_id  INTEGER NOT NULL,
    command  TEXT    NOT NULL,
    PRIMARY KEY (guild_id, role_id, command)
);
CREATE TABLE IF NOT EXISTS modrole_emojis (
    guild_id INTEGER NOT NULL,
    role_id  INTEGER NOT NULL,
    command  TEXT    NOT NULL,
    emoji    TEXT    NOT NULL,
    PRIMARY KEY (guild_id, role_id, command)
);
CREATE TABLE IF NOT EXISTS modrole_limits (
    guild_id       INTEGER NOT NULL,
    role_id        INTEGER NOT NULL,
    command        TEXT    NOT NULL,
    max_actions    INTEGER NOT NULL,
    window_seconds INTEGER NOT NULL,
    PRIMARY KEY (guild_id, role_id, command)
);
CREATE TABLE IF NOT EXISTS modrole_actions (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    role_id  INTEGER NOT NULL,
    command  TEXT    NOT NULL,
    ts       REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_modrole_actions_lookup
    ON modrole_actions (guild_id, user_id, command, ts);
"""


class ModroleStore:
    """SQLite-backed storage with an in-memory per-guild cache."""

    def __init__(self, path: str = DB_PATH) -> None:
        self.path = path
        self._db: Optional[aiosqlite.Connection] = None
        self._lock = asyncio.Lock()   # serialises all DB access on the shared connection
        self._cache: Dict[int, Dict[int, RoleConfig]] = {}

    async def _conn(self) -> aiosqlite.Connection:
        if self._db is None:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            self._db = await aiosqlite.connect(self.path, timeout=30)
            await self._db.execute("PRAGMA journal_mode=WAL;")
            await self._db.executescript(_SCHEMA)
            await self._db.commit()
        return self._db

    async def close(self) -> None:
        async with self._lock:
            if self._db is not None:
                await self._db.close()
                self._db = None

    # ---- configuration ---------------------------------------------------- #

    async def guild_config(self, guild_id: int) -> Dict[int, RoleConfig]:
        cached = self._cache.get(guild_id)
        if cached is not None:
            return cached
        async with self._lock:
            db = await self._conn()
            roles: Dict[int, RoleConfig] = {}
            async with db.execute("SELECT role_id FROM modroles WHERE guild_id = ?", (guild_id,)) as cur:
                for (role_id,) in await cur.fetchall():
                    roles[role_id] = RoleConfig(role_id)
            async with db.execute(
                "SELECT role_id, command FROM modrole_permissions WHERE guild_id = ?", (guild_id,)
            ) as cur:
                for role_id, command in await cur.fetchall():
                    if role_id in roles:
                        roles[role_id].permissions.add(command)
            async with db.execute(
                "SELECT role_id, command, emoji FROM modrole_emojis WHERE guild_id = ?", (guild_id,)
            ) as cur:
                for role_id, command, emoji in await cur.fetchall():
                    if role_id in roles:
                        roles[role_id].emojis[command] = emoji
            async with db.execute(
                "SELECT role_id, command, max_actions, window_seconds FROM modrole_limits WHERE guild_id = ?",
                (guild_id,),
            ) as cur:
                for role_id, command, max_actions, window in await cur.fetchall():
                    if role_id in roles:
                        roles[role_id].limits[command] = Limit(int(max_actions), int(window))
            self._cache[guild_id] = roles
            return roles

    async def add_role(self, guild_id: int, role_id: int, added_by: int) -> bool:
        async with self._lock:
            db = await self._conn()
            cur = await db.execute(
                "INSERT OR IGNORE INTO modroles (guild_id, role_id, added_by, added_at) VALUES (?, ?, ?, ?)",
                (guild_id, role_id, added_by, time.time()),
            )
            await db.commit()
            self._cache.pop(guild_id, None)
            return cur.rowcount > 0

    async def remove_role(self, guild_id: int, role_id: int) -> bool:
        async with self._lock:
            db = await self._conn()
            cur = await db.execute("DELETE FROM modroles WHERE guild_id = ? AND role_id = ?", (guild_id, role_id))
            for table in ("modrole_permissions", "modrole_emojis", "modrole_limits"):
                await db.execute(f"DELETE FROM {table} WHERE guild_id = ? AND role_id = ?", (guild_id, role_id))
            await db.commit()
            self._cache.pop(guild_id, None)
            return cur.rowcount > 0

    async def save_permissions(self, guild_id: int, role_id: int,
                               permissions: Set[str], emojis: Dict[str, str]) -> bool:
        """Replace a role's enabled permissions and emoji map. Returns False if the role isn't a Modrole."""
        async with self._lock:
            db = await self._conn()
            async with db.execute(
                "SELECT 1 FROM modroles WHERE guild_id = ? AND role_id = ?", (guild_id, role_id)
            ) as cur:
                if await cur.fetchone() is None:
                    return False
            try:
                await db.execute("DELETE FROM modrole_permissions WHERE guild_id = ? AND role_id = ?", (guild_id, role_id))
                await db.execute("DELETE FROM modrole_emojis WHERE guild_id = ? AND role_id = ?", (guild_id, role_id))
                await db.executemany(
                    "INSERT INTO modrole_permissions (guild_id, role_id, command) VALUES (?, ?, ?)",
                    [(guild_id, role_id, c) for c in sorted(permissions)],
                )
                await db.executemany(
                    "INSERT INTO modrole_emojis (guild_id, role_id, command, emoji) VALUES (?, ?, ?, ?)",
                    [(guild_id, role_id, c, e) for c, e in sorted(emojis.items())],
                )
                await db.commit()
            except Exception:
                await db.rollback()
                raise
            finally:
                self._cache.pop(guild_id, None)
            return True

    async def save_limits(self, guild_id: int, role_id: int, limits: Dict[str, Limit]) -> bool:
        async with self._lock:
            db = await self._conn()
            async with db.execute(
                "SELECT 1 FROM modroles WHERE guild_id = ? AND role_id = ?", (guild_id, role_id)
            ) as cur:
                if await cur.fetchone() is None:
                    return False
            try:
                await db.execute("DELETE FROM modrole_limits WHERE guild_id = ? AND role_id = ?", (guild_id, role_id))
                await db.executemany(
                    "INSERT INTO modrole_limits (guild_id, role_id, command, max_actions, window_seconds) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(guild_id, role_id, c, l.max_actions, l.window) for c, l in sorted(limits.items())],
                )
                await db.commit()
            except Exception:
                await db.rollback()
                raise
            finally:
                self._cache.pop(guild_id, None)
            return True

    # ---- action log ------------------------------------------------------- #
    # Callers must hold ``self._lock`` for the count+insert sequence; see ModroleService.consume.

    async def _usage(self, guild_id: int, user_id: int, command: str, since: float, max_actions: int) -> Tuple[int, Optional[float]]:
        """
        Return (actions in window, timestamp of the action whose expiry frees the next slot).
        The second value is only meaningful when count >= max_actions.
        """
        db = await self._conn()
        params = (guild_id, user_id, command, since)
        where = "guild_id = ? AND user_id = ? AND command = ? AND ts > ?"
        async with db.execute(f"SELECT COUNT(*) FROM modrole_actions WHERE {where}", params) as cur:
            (count,) = await cur.fetchone()
        count = int(count or 0)
        blocking_ts = None
        if count >= max_actions:
            async with db.execute(
                f"SELECT ts FROM modrole_actions WHERE {where} ORDER BY ts ASC LIMIT 1 OFFSET ?",
                (*params, count - max_actions),
            ) as cur:
                row = await cur.fetchone()
                blocking_ts = row[0] if row else None
        return count, blocking_ts

    async def usage(self, guild_id: int, user_id: int, command: str, since: float, max_actions: int) -> Tuple[int, Optional[float]]:
        async with self._lock:
            return await self._usage(guild_id, user_id, command, since, max_actions)

    async def _record_action(self, grant: Grant, ts: float) -> int:
        db = await self._conn()
        cur = await db.execute(
            "INSERT INTO modrole_actions (guild_id, user_id, role_id, command, ts) VALUES (?, ?, ?, ?, ?)",
            (grant.guild_id, grant.user_id, grant.role_id, grant.command, ts),
        )
        await db.commit()
        return cur.lastrowid

    async def delete_action(self, action_id: int) -> None:
        async with self._lock:
            db = await self._conn()
            await db.execute("DELETE FROM modrole_actions WHERE id = ?", (action_id,))
            await db.commit()

    async def prune_actions(self, older_than: float) -> int:
        async with self._lock:
            db = await self._conn()
            cur = await db.execute("DELETE FROM modrole_actions WHERE ts < ?", (older_than,))
            await db.commit()
            return cur.rowcount


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #

class ModroleService:
    def __init__(self) -> None:
        self.registry = PermissionRegistry()
        self.store = ModroleStore()

    # ---- instrumentation -------------------------------------------------- #

    def instrument(self, command: commands.Command) -> None:
        """Wrap native permission checks on ``command`` (and its subcommands)."""
        stack = [command]
        while stack:
            cmd = stack.pop()
            if isinstance(cmd, commands.Group):
                stack.extend(cmd.commands)
            self._instrument_one(cmd)

    def _instrument_one(self, command: commands.Command) -> None:
        key = command.qualified_name.lower()
        if getattr(command.callback, "__modrole_exempt__", False) or self.registry.is_protected(key):
            return
        required: Dict[str, bool] = {}
        found = False
        for index, predicate in enumerate(command.checks):
            if getattr(predicate, "__modrole_wrapped__", False):
                found = True
                required.update(getattr(predicate, "__modrole_perms__", {}))
                continue
            if getattr(predicate, "__qualname__", "") not in _PERMISSION_CHECK_QUALNAMES:
                continue
            perms = _closure_perms(predicate)
            required.update(perms)
            command.checks[index] = self._wrap(predicate, perms)  # in place: shared with hybrid app command
            found = True
        if found:
            self.registry.register(
                key,
                description=command.short_doc or command.help or "",
                discord_perms=[p for p, v in required.items() if v],
                command=command,
            )

    def _wrap(self, original: Callable[[Any], Any], perms: Dict[str, bool]) -> Callable[[Any], Any]:
        service = self

        async def modrole_permission_check(ctx: commands.Context) -> bool:
            try:
                return await discord.utils.maybe_coroutine(original, ctx)
            except commands.MissingPermissions:
                if await service.authorize(ctx):
                    return True
                raise

        modrole_permission_check.__modrole_wrapped__ = True
        modrole_permission_check.__modrole_perms__ = dict(perms)
        modrole_permission_check.__modrole_original__ = original
        return modrole_permission_check

    # ---- authorization ---------------------------------------------------- #

    async def granting_roles(self, member: discord.Member, command: str,
                             config: Optional[Dict[int, RoleConfig]] = None) -> List[Tuple[discord.Role, RoleConfig]]:
        if config is None:
            config = await self.store.guild_config(member.guild.id)
        if not config:
            return []
        result = []
        for role in member.roles:
            rc = config.get(role.id)
            if rc is not None and command in rc.permissions:
                result.append((role, rc))
        return result

    async def _evaluate(self, member: discord.Member, command: str, config: Dict[int, RoleConfig], *,
                        locked: bool) -> Tuple[Optional[Grant], Optional[ModroleLimitReached]]:
        """
        Return (grant, None) if allowed, (None, error) if rate-limited, (None, None) if not granted.
        ``config`` must be loaded by the caller so this never needs the store lock itself.
        """
        granting = await self.granting_roles(member, command, config)
        if not granting:
            return None, None
        now = time.time()
        # A role without a limit for this command wins outright.
        for role, rc in granting:
            if command not in rc.limits:
                return Grant(member.guild.id, member.id, command, role.id), None
        best_error: Optional[ModroleLimitReached] = None
        usage = self.store._usage if locked else self.store.usage
        # Most permissive role wins: the member is allowed if any granting role has room.
        for role, rc in granting:
            limit = rc.limits[command]
            count, blocking_ts = await usage(member.guild.id, member.id, command, now - limit.window, limit.max_actions)
            if count < limit.max_actions:
                return Grant(member.guild.id, member.id, command, role.id), None
            retry = (blocking_ts + limit.window - now) if blocking_ts is not None else limit.window
            if best_error is None or retry < best_error.retry_after:
                best_error = ModroleLimitReached(command, limit, retry)
        return None, best_error

    async def authorize(self, ctx: commands.Context) -> bool:
        """
        Check-time authorization. Does NOT consume an action; that happens in
        ``before_invoke`` so help menus calling ``can_run`` never use up limits.
        Raises ModroleLimitReached when the member is granted but out of actions.
        """
        if ctx.guild is None or ctx.command is None or not isinstance(ctx.author, discord.Member):
            return False
        key = ctx.command.qualified_name.lower()
        if key not in self.registry or self.registry.is_protected(key):
            return False
        # Groups with invoke_without_command=False run their own checks before every
        # subcommand. Let those through when the member holds the subcommand being
        # invoked; the subcommand's own check (and limit) still applies right after.
        if isinstance(ctx.command, commands.Group) and not ctx.command.invoke_without_command:
            sub = _peek_subcommand(ctx, ctx.command)
            if sub is not None:
                sub_key = sub.qualified_name.lower()
                config = await self.store.guild_config(ctx.guild.id)
                for role in ctx.author.roles:
                    rc = config.get(role.id)
                    if rc and any(p == sub_key or p.startswith(sub_key + " ") for p in rc.permissions):
                        return True
        cache: Dict[str, Any] = ctx.__dict__.setdefault("_modrole_checks", {})
        if key in cache:
            outcome = cache[key]
        else:
            config = await self.store.guild_config(ctx.guild.id)
            grant, error = await self._evaluate(ctx.author, key, config, locked=False)
            outcome = grant or error
            cache[key] = outcome
        if isinstance(outcome, ModroleLimitReached):
            raise outcome
        if outcome is None:
            return False
        ctx.__dict__.setdefault("_modrole_pending", {})[key] = outcome
        return True

    async def consume(self, ctx: commands.Context) -> Optional[Grant]:
        """
        Called from the bot-wide before_invoke hook. If this invocation was authorized
        via a Modrole, atomically re-check the limit and record the action.
        """
        if ctx.command is None:
            return None
        key = ctx.command.qualified_name.lower()
        pending = ctx.__dict__.get("_modrole_pending", {})
        if key not in pending or not isinstance(ctx.author, discord.Member):
            return None
        # Load config before taking the store lock (guild_config takes it too, and it isn't re-entrant).
        config = await self.store.guild_config(ctx.guild.id)
        async with self.store._lock:
            grant, error = await self._evaluate(ctx.author, key, config, locked=True)
            if error is not None:
                raise error
            if grant is None:  # permission was revoked between check and invoke
                entry = self.registry.get(key)
                raise commands.MissingPermissions(list(entry.discord_perms) if entry else [])
            grant.action_id = await self.store._record_action(grant, time.time())
        ctx.__dict__["_modrole_grant"] = grant
        return grant

    async def refund(self, ctx: commands.Context) -> None:
        grant: Optional[Grant] = ctx.__dict__.pop("_modrole_grant", None)
        if grant is not None and grant.action_id is not None:
            await self.store.delete_action(grant.action_id)

    async def success_emoji(self, ctx: commands.Context) -> Optional[str]:
        grant: Optional[Grant] = ctx.__dict__.get("_modrole_grant")
        if grant is None or ctx.guild is None:
            return None
        config = await self.store.guild_config(ctx.guild.id)
        rc = config.get(grant.role_id)
        if rc and grant.command in rc.emojis:
            return rc.emojis[grant.command]
        # Fall back to any other granting role that configured an emoji for this command.
        if isinstance(ctx.author, discord.Member):
            for _, other in await self.granting_roles(ctx.author, grant.command):
                if grant.command in other.emojis:
                    return other.emojis[grant.command]
        return None


def _peek_subcommand(ctx: commands.Context, group: commands.Group) -> Optional[commands.Command]:
    """Look at the next word of a prefix invocation without consuming it."""
    view = getattr(ctx, "view", None)
    if ctx.interaction is not None or view is None:
        return None
    index, previous = view.index, view.previous
    try:
        view.skip_ws()
        word = view.get_word()
    finally:
        view.index, view.previous = index, previous
    return group.all_commands.get(word) if word else None


def _closure_perms(predicate: Callable) -> Dict[str, bool]:
    try:
        cells = dict(zip(predicate.__code__.co_freevars, predicate.__closure__ or ()))
        perms = cells["perms"].cell_contents
        return dict(perms) if isinstance(perms, dict) else {}
    except (AttributeError, KeyError, ValueError):
        return {}


modrole = ModroleService()
