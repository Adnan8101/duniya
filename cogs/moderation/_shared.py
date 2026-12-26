"""Checks and channel/role state shared by the moderation and voice commands (not a cog)."""
import asyncio
import types
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import NamedTuple

import aiosqlite
import discord
from discord.ext import commands

from core.v2 import V2
from utils.config import OWNER_IDS
from utils.modrole import ModroleLimitReached, format_duration, modrole
from utils.Tools import is_topcheck_enabled

DB_PATH = "db/moderation.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS channel_perm_state (
    guild_id   INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    permission TEXT    NOT NULL,
    previous   INTEGER,
    PRIMARY KEY (guild_id, channel_id, permission)
);
CREATE TABLE IF NOT EXISTS temp_roles (
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    role_id    INTEGER NOT NULL,
    expires_at REAL    NOT NULL,
    PRIMARY KEY (guild_id, user_id, role_id)
);
"""


@asynccontextmanager
async def open_db():
    async with aiosqlite.connect(DB_PATH, timeout=30) as db:
        await db.executescript(_SCHEMA)
        yield db


def audit_reason(text: str) -> str:
    """Discord rejects the whole request when an audit log reason is over 512 characters."""
    return text if len(text) <= 512 else text[:511] + "\u2026"


async def is_banned(guild, user) -> bool:
    try:
        await guild.fetch_ban(user)
        return True
    except discord.NotFound:
        return False


async def send_dm(user, text: str):
    """DM ``user``. Returns the message, or None when their DMs are closed."""
    try:
        return await user.send(view=V2.simple(text))
    except discord.HTTPException:
        return None


async def retract_dm(message):
    """The announced action failed, so take the DM about it back."""
    if message is not None:
        try:
            await message.delete()
        except discord.HTTPException:
            pass


# --- rank checks ----------------------------------------------------------- #

def rank_error(guild, author, target, verb: str):
    """Why ``author`` may not ``verb`` the member ``target``, or None."""
    if target.id == guild.owner_id:
        return f"I can't {verb} the Server Owner!"
    if author.id != guild.owner_id and target.top_role >= author.top_role:
        return f"You can't {verb} a user with a higher or equal role!"
    if target.top_role >= guild.me.top_role:
        return f"I can't {verb} a user with a higher or equal role!"
    return None


def role_error(guild, author, role):
    """Why ``author`` may not give or take ``role`` through the bot, or None."""
    if role.is_default():
        return "The @everyone role can't be given or removed."
    if role.managed:
        return f"{role.mention} is managed by a bot, an integration or Server Boosts, so it can't be given or removed by hand."
    if role >= guild.me.top_role:
        return f"{role.mention} is higher than or equal to my top role. Move my role above it and try again."
    if author.id != guild.owner_id and role >= author.top_role:
        return f"You can't manage {role.mention} because it is higher than or equal to your top role!"
    return None


# --- permission checks for buttons, modals and other channels --------------- #

class Denied(Exception):
    """The person pressing a button may not do this. The message is shown to them."""


def raw_permissions(channel, member):
    # TextChannel.permissions_for drops every permission when the channel is hidden from
    # the member, which would stop a moderator from unhiding a channel they just hid.
    return discord.abc.GuildChannel.permissions_for(channel, member)


async def check_click(interaction, command: str, perm: str, *, channel=None, top_check: bool = False):
    """Apply ``command``'s permission rules to a button press or modal submit.

    Raises :class:`Denied`. Returns a coroutine function that gives a used Modrole
    action back; await it when the action fails.
    """
    member = interaction.user
    exempt = member.id == interaction.guild.owner_id or member.id in OWNER_IDS
    if top_check and not exempt and await is_topcheck_enabled(interaction.guild.id):
        if member.top_role <= interaction.guild.me.top_role:
            raise Denied("Your top role must be **higher** than my top role to use this command.")
    permissions = raw_permissions(channel, member) if channel is not None else interaction.permissions
    fake = types.SimpleNamespace(guild=interaction.guild, author=member, interaction=interaction,
                                 command=interaction.client.get_command(command))
    if not getattr(permissions, perm):
        try:
            allowed = await modrole.authorize(fake) and await modrole.consume(fake)
        except ModroleLimitReached as error:
            raise Denied(f"You've reached your Modrole limit for `{command}`. Try again in **{format_duration(max(1, error.retry_after))}**.") from None
        except commands.MissingPermissions:
            allowed = None
        if not allowed:
            raise Denied(f"You need the **{perm.replace('_', ' ').title()}** permission to use `{command}`.")

    async def refund():
        await modrole.refund(fake)

    return refund


async def allowed_in(ctx, channel, perm: str) -> bool:
    """has_permissions only looks at the channel the command was typed in; check the target too."""
    if channel == ctx.channel or getattr(raw_permissions(channel, ctx.author), perm):
        return True
    if ctx.__dict__.get("_modrole_grant") is not None:
        return True
    return bool(await modrole.authorize(ctx) and await modrole.consume(ctx))


async def tell(interaction, text: str):
    """Private answer to a button or modal, whether or not it was deferred."""
    if interaction.response.is_done():
        await interaction.followup.send(view=V2.simple(text), ephemeral=True)
    else:
        await interaction.response.send_message(view=V2.simple(text), ephemeral=True)


# --- lock / hide state ------------------------------------------------------ #

_guild_locks = defaultdict(asyncio.Lock)


class Result(NamedTuple):
    changed: int = 0
    untouched: int = 0          # channels that were, or stay, denied for another reason
    failed: int = 0
    still_closed: bool = False  # neutral here, but @everyone lacks it server-wide


def everyone_lacks(channel, perm: str) -> bool:
    """Whether @everyone lacks ``perm`` here, from the channel or from the server-wide role."""
    role = channel.guild.default_role
    value = getattr(channel.overwrites_for(role), perm)
    return value is False or (value is None and not getattr(role.permissions, perm))


async def deny_everyone(channels, *perms, reason: str):
    """Deny ``perms`` to @everyone and remember the old values. Other overwrites are kept.

    Channels that already deny them are left alone and not remembered, so undoing this
    later never opens a channel that was closed for another reason.
    """
    channels = list(channels)
    if not channels:
        return Result()
    guild = channels[0].guild
    role = guild.default_role
    reason = audit_reason(reason)
    changed = failed = 0
    async with _guild_locks[guild.id]:
        # Read everything first: changing a category also changes the channels synced to it.
        todo = []
        for channel in channels:
            overwrite = channel.overwrites_for(role)
            before = {perm: getattr(overwrite, perm) for perm in perms}
            before = {perm: value for perm, value in before.items() if value is not False}
            if before:
                todo.append((channel, before))
        async with open_db() as db:
            await db.executemany(
                "INSERT OR REPLACE INTO channel_perm_state (guild_id, channel_id, permission, previous) VALUES (?, ?, ?, ?)",
                [(guild.id, channel.id, perm, value) for channel, before in todo for perm, value in before.items()],
            )
            await db.commit()
            for channel, before in todo:
                overwrite = channel.overwrites_for(role)
                for perm in before:
                    setattr(overwrite, perm, False)
                try:
                    await channel.set_permissions(role, overwrite=overwrite, reason=reason)
                    changed += 1
                except discord.HTTPException:
                    failed += 1
                    await _forget(db, channel, before)
    return Result(changed, len(channels) - len(todo), failed)


async def restore_everyone(channels, *perms, reason: str, remembered_only: bool = False):
    """Put back what deny_everyone changed. Other overwrites are kept.

    A denied permission without a remembered value goes back to neutral, or is left
    alone when ``remembered_only`` is set.
    """
    channels = list(channels)
    if not channels:
        return Result()
    guild = channels[0].guild
    role = guild.default_role
    reason = audit_reason(reason)
    changed = untouched = failed = 0
    still_closed = False
    async with _guild_locks[guild.id]:
        async with open_db() as db:
            async with db.execute("SELECT channel_id, permission, previous FROM channel_perm_state WHERE guild_id = ?", (guild.id,)) as cursor:
                saved = {(row[0], row[1]): row[2] for row in await cursor.fetchall()}
            for channel in channels:
                overwrite = channel.overwrites_for(role)
                denied = [perm for perm in perms if getattr(overwrite, perm) is False]
                undo = [perm for perm in denied if not remembered_only or (channel.id, perm) in saved]
                if len(undo) < len(denied):
                    untouched += 1
                for perm in undo:
                    setattr(overwrite, perm, True if saved.get((channel.id, perm)) else None)
                if any(getattr(overwrite, perm) is None and not getattr(role.permissions, perm) for perm in perms):
                    still_closed = True
                if undo:
                    try:
                        await channel.set_permissions(role, overwrite=None if overwrite.is_empty() else overwrite, reason=reason)
                        changed += 1
                    except discord.HTTPException:
                        failed += 1
                        continue
                if any((channel.id, perm) in saved for perm in perms):
                    await _forget(db, channel, perms)
    return Result(changed, untouched, failed, still_closed)


async def _forget(db, channel, perms):
    await db.executemany(
        "DELETE FROM channel_perm_state WHERE guild_id = ? AND channel_id = ? AND permission = ?",
        [(channel.guild.id, channel.id, perm) for perm in perms],
    )
    await db.commit()


async def forget_reopened(before, after):
    """Someone reopened the channel by hand: drop the remembered value, it is out of date."""
    role = after.guild.default_role
    old, new = before.overwrites_for(role), after.overwrites_for(role)
    reopened = [perm for perm in ("send_messages", "view_channel", "connect")
                if getattr(old, perm) is False and getattr(new, perm) is not False]
    if reopened:
        async with open_db() as db:
            await _forget(db, after, reopened)
