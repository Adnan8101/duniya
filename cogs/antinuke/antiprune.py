import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiPrune(AntiNukeBase):
    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        guild = member.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.member_prune, "prune", "member_prune")
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Member Prune | Unwhitelisted User")
