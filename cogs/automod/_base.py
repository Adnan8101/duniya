import discord
from discord.ext import commands
import aiosqlite
from datetime import timedelta
from utils.emojis import E, emoji_url
from utils.logger import logger
from core.v2 import V2

_settings = {}      # guild_id -> settings, read for every message
_generation = 0     # bumped on every change, so a load that was already running is not cached


def invalidate_automod(guild_id: int) -> None:
    """Call after every write to db/automod.db."""
    global _generation
    _generation += 1
    _settings.pop(guild_id, None)


async def get_automod_settings(guild_id: int) -> dict:
    settings = _settings.get(guild_id)
    if settings is not None:
        return settings
    generation = _generation
    settings = {"punishments": {}, "ignored": set(), "log_channel": None}
    async with aiosqlite.connect("db/automod.db") as db:
        async with db.execute("SELECT enabled FROM automod WHERE guild_id = ?", (guild_id,)) as c:
            row = await c.fetchone()
        if row and row[0] == 1:
            # Stored as "Anti spam", "Anti caps", ... so compare without looking at the case.
            async with db.execute("SELECT event, punishment FROM automod_punishments WHERE guild_id = ?", (guild_id,)) as c:
                settings["punishments"] = {event.lower(): punishment for event, punishment in await c.fetchall()}
            async with db.execute("SELECT type, id FROM automod_ignored WHERE guild_id = ?", (guild_id,)) as c:
                settings["ignored"] = {(itype, iid) for itype, iid in await c.fetchall()}
            async with db.execute("SELECT log_channel FROM automod_logging WHERE guild_id = ?", (guild_id,)) as c:
                lrow = await c.fetchone()
                settings["log_channel"] = lrow[0] if lrow else None
    if generation == _generation:
        _settings[guild_id] = settings
    return settings


class AutomodBase(commands.Cog):
    feature_name: str = ""
    default_punishment: str = "Mute"
    default_duration_mins: int = 5
    action_label: str = "Violation"
    reason_label: str = "Automod violation"
    checks_edits: bool = True  # editing a message must not be a way around the filter

    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if self.checks_edits and before.content != after.content:
            await self.on_message(after)

    async def get_automod_context(self, guild_id: int, member: discord.Member, channel_id: int):
        settings = await get_automod_settings(guild_id)
        event = self.feature_name.lower()
        if event not in settings["punishments"]:
            return None
        ignored = settings["ignored"]
        if ("channel", channel_id) in ignored or any(("role", r.id) in ignored for r in member.roles):
            return None
        return settings["punishments"][event] or self.default_punishment, settings["log_channel"]

    def is_exempt(self, message: discord.Message) -> bool:
        if message.author.bot or message.webhook_id or not message.guild:
            return True
        guild = message.guild
        author = message.author
        if author.id in (guild.owner_id, self.bot.user.id):
            return True
        if isinstance(author, discord.Member) and guild.me and author.top_role >= guild.me.top_role:
            return True
        return False

    async def execute_punishment(
        self,
        message: discord.Message,
        punishment: str,
        log_channel_id: int | None,
        *,
        delete_msg: bool = True,
        mute_duration: timedelta | None = None,
        reason: str | None = None,
        action_label: str | None = None,
    ):
        guild = message.guild
        user = message.author
        channel = message.channel
        reason_text = reason or self.reason_label
        action_taken = []
        failures = []
        if delete_msg or punishment == "Delete":
            try:
                await message.delete()
                if punishment == "Delete":
                    action_taken.append("Deleted Message")
            except discord.NotFound:
                pass
            except discord.HTTPException as e:
                failures.append(f"Delete message: {e}")
        try:
            if punishment == "Mute":
                dur = mute_duration or timedelta(minutes=self.default_duration_mins)
                await user.edit(timed_out_until=discord.utils.utcnow() + dur, reason=reason_text)
                mins = int(dur.total_seconds() // 60)
                action_taken.append(f"Muted ({mins} minutes)" if mins else "Muted")
            elif punishment == "Kick":
                await user.kick(reason=reason_text)
                action_taken.append("Kicked")
            elif punishment == "Ban":
                await guild.ban(user, reason=reason_text)
                action_taken.append("Banned")
        except discord.HTTPException as e:
            failures.append(f"{punishment}: {e}")
        if failures:
            logger.warning("AUTOMOD", f"{self.feature_name} in {guild.name} ({guild.id}), user {user.id}: {'; '.join(failures)}")

        if action_taken:
            simple_embed = discord.Embed(title="Automod", color=0x000000)
            simple_embed.description = f"{E.VERIFIED} | {user.mention} has been successfully **{', '.join(action_taken)}** for **{action_label or self.action_label}.**"
            simple_embed.set_thumbnail(url=emoji_url(E.AUTOMOD))
            simple_embed.set_footer(text='Use the "automod logging" command to get automod logs if it is not enabled.', icon_url=self.bot.user.display_avatar.url)
            try:
                await channel.send(delete_after=30, view=V2.embed_to_v2(simple_embed))
            except discord.HTTPException:
                pass

        log_channel = guild.get_channel(log_channel_id) if log_channel_id else None
        if log_channel:
            log_embed = discord.Embed(title=f"Automod Log: {action_label or self.action_label}", color=0x000000)
            log_embed.add_field(name="User", value=user.mention, inline=False)
            log_embed.add_field(name="Action", value=", ".join(action_taken) or "None", inline=False)
            if failures:
                log_embed.add_field(name="Failed", value="\n".join(failures)[:1000], inline=False)
            log_embed.add_field(name="Channel", value=channel.mention, inline=False)
            log_embed.add_field(name="Message Content", value=(message.content or "")[:1000] or "None", inline=False)
            log_embed.add_field(name="Reason", value=reason_text, inline=False)
            log_embed.set_author(name=str(user), icon_url=user.display_avatar.url)
            log_embed.set_thumbnail(url=user.display_avatar.url)
            log_embed.timestamp = discord.utils.utcnow()
            try:
                await log_channel.send(view=V2.embed_to_v2(log_embed))
            except discord.HTTPException as e:
                logger.warning("AUTOMOD", f"Could not write to the automod log channel in {guild.name} ({guild.id}): {e}")
