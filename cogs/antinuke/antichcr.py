import discord
from discord.ext import commands
import asyncio
from ._base import AntiNukeBase

class AntiChannelCreate(AntiNukeBase):
    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        guild = channel.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.channel_create, "chcr", "channel_create", target_id=channel.id, max_requests=2, interval=10, cooldown_duration=300)
        if not entry:
            return
        try:
            await channel.delete(reason="Channel Create | Unwhitelisted User")
        except Exception:
            pass
        await self.ban_executor(guild, entry.user, "Channel Create | Unwhitelisted User")
