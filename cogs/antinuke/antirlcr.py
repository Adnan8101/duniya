import discord
from ._base import AntiNukeBase

class AntiRoleCreate(AntiNukeBase):
    actions = {discord.AuditLogAction.role_create: ("rlcr", "Role Create")}

    async def applies(self, entry: discord.AuditLogEntry) -> bool:
        # Discord makes a managed role when a bot is added; Bot Add covers that.
        role = await self.wait_for(lambda: entry.guild.get_role(entry.target.id), 1)
        return not (role and role.managed)

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        self.mark_attacker_item(entry.target.id)
        await self.bot.http.delete_role(entry.guild.id, entry.target.id, reason=reason)
