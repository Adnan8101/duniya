import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiBotAdd(AntiNukeBase):
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if not member.bot:
            return
        guild = member.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.bot_add, "botadd", "bot_add", target_id=member.id)
        if not entry:
            return
        await self.ban_executor(guild, member, "Bot Add | Unwhitelisted User")
        await self.ban_executor(guild, entry.user, "Bot Add | Unwhitelisted User")
