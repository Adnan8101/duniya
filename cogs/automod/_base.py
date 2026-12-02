import discord
from discord.ext import commands
import aiosqlite
from datetime import timedelta
from utils.emojis import E, emoji_url
from core.v2 import V2

class AutomodBase(commands.Cog):
    feature_name: str = ""
    default_punishment: str = "Mute"
    default_duration_mins: int = 5
    action_label: str = "Violation"
    reason_label: str = "Automod violation"

    def __init__(self, bot):
        self.bot = bot

    async def get_automod_context(self, guild_id: int, member: discord.Member, channel_id: int):
        async with aiosqlite.connect("db/automod.db") as db:
            async with db.execute("SELECT enabled FROM automod WHERE guild_id = ?", (guild_id,)) as c:
                row = await c.fetchone()
                if not row or row[0] != 1:
                    return None
            async with db.execute(
                "SELECT punishment FROM automod_punishments WHERE guild_id = ? AND event = ?",
                (guild_id, self.feature_name),
            ) as c:
                prow = await c.fetchone()
                if not prow:
                    return None
                punishment = prow[0]
            async with db.execute(
                "SELECT type, id FROM automod_ignored WHERE guild_id = ?",
                (guild_id,),
            ) as c:
                ignored = await c.fetchall()
            for itype, iid in ignored:
                if itype == "channel" and iid == channel_id:
                    return None
                if itype == "role" and any(r.id == iid for r in member.roles):
                    return None
            async with db.execute(
                "SELECT log_channel FROM automod_logging WHERE guild_id = ?",
                (guild_id,),
            ) as c:
                lrow = await c.fetchone()
                log_channel_id = lrow[0] if lrow else None
        return punishment, log_channel_id

    def is_exempt(self, message: discord.Message) -> bool:
        if message.author.bot or not message.guild:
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
        try:
            if delete_msg or punishment == "Delete":
                try:
                    await message.delete()
                except Exception:
                    pass
                if punishment == "Delete":
                    action_taken.append("Deleted Message")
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
            if not action_taken:
                action_taken.append(punishment or self.default_punishment)

            simple_embed = discord.Embed(title="Automod", color=0x000000)
            simple_embed.description = f"{E.VERIFIED} | {user.mention} has been successfully **{', '.join(action_taken)}** for **{action_label or self.action_label}.**"
            simple_embed.set_thumbnail(url=emoji_url(E.AUTOMOD))
            simple_embed.set_footer(text='Use the "automod logging" command to get automod logs if it is not enabled.', icon_url=self.bot.user.display_avatar.url)
            await channel.send(delete_after=30, view=V2.embed_to_v2(simple_embed))

            if log_channel_id:
                log_channel = guild.get_channel(log_channel_id)
                if log_channel:
                    log_embed = discord.Embed(title=f"Automod Log: {action_label or self.action_label}", color=0x000000)
                    log_embed.add_field(name="User", value=user.mention, inline=False)
                    log_embed.add_field(name="Action", value=", ".join(action_taken), inline=False)
                    log_embed.add_field(name="Channel", value=channel.mention, inline=False)
                    log_embed.add_field(name="Message Content", value=(message.content or "")[:1000] or "None", inline=False)
                    log_embed.add_field(name="Reason", value=reason_text, inline=False)
                    log_embed.set_author(name=str(user), icon_url=user.display_avatar.url)
                    log_embed.set_thumbnail(url=user.display_avatar.url)
                    log_embed.timestamp = discord.utils.utcnow()
                    await log_channel.send(view=V2.embed_to_v2(log_embed))
        except Exception:
            pass
