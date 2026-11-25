import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiRoleUpdate(AntiNukeBase):
    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role):
        guild = before.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.role_update, "rlup", "role_update", target_id=before.id)
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Role Update | Unwhitelisted User")
        try:
            await after.edit(
                name=before.name,
                permissions=before.permissions,
                color=before.color,
                hoist=before.hoist,
                mentionable=before.mentionable,
                reason="Role Update | Unwhitelisted User",
            )
        except Exception:
            pass
