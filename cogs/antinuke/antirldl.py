import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiRoleDelete(AntiNukeBase):
    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        guild = role.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.role_delete, "rldl", "role_delete")
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Role Delete | Unwhitelisted User")
        try:
            recreated = await guild.create_role(
                name=role.name,
                permissions=role.permissions,
                color=role.color,
                hoist=role.hoist,
                mentionable=role.mentionable,
                reason="Role Delete | Unwhitelisted User",
            )
            await recreated.edit(position=role.position)
        except Exception:
            pass
