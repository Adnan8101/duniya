import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiKick(AntiNukeBase):
    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        guild = member.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.kick, "kick", "member_kick", target_id=member.id, max_requests=6)
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Member Kick | Unwhitelisted User")
