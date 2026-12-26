import discord
from discord.ext import commands
from ._base import AntiNukeBase, recall, remember

class AntiRoleDelete(AntiNukeBase):
    actions = {discord.AuditLogAction.role_delete: ("rldl", "Role Delete")}

    def __init__(self, bot):
        super().__init__(bot)
        self._deleted = {}

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        remember(self._deleted, role.id, role)
        await self.warn_missing_access(role.guild)

    async def applies(self, entry: discord.AuditLogEntry) -> bool:
        # A managed role disappears together with its bot; nobody deleted it by hand.
        role = await self.wait_for(lambda: recall(self._deleted, entry.target.id), 1)
        return not (role and role.managed)

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        if self.is_attacker_item(entry.target.id):
            return
        role = await self.wait_for(lambda: recall(self._deleted, entry.target.id))
        if role is None:
            return
        recreated = await entry.guild.create_role(
            name=role.name,
            permissions=role.permissions,
            color=role.color,
            hoist=role.hoist,
            mentionable=role.mentionable,
            reason=reason,
        )
        await recreated.edit(position=role.position)
