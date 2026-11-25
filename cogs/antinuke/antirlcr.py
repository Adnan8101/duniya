import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiRoleCreate(AntiNukeBase):
    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        guild = role.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.role_create, "rlcr", "role_create")
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Role Create | Unwhitelisted User")
        try:
            await role.delete(reason="Role Create | Unwhitelisted User")
        except Exception:
            pass
