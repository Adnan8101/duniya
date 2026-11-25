import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiUnban(AntiNukeBase):
    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.unban, "ban", "member_unban", target_id=user.id)
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Member Unban | Unwhitelisted User")
        await self.ban_executor(guild, user, "Reverting Unban | Unwhitelisted User")
