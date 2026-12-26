import discord
from ._base import AntiNukeBase

class AntiRoleUpdate(AntiNukeBase):
    actions = {discord.AuditLogAction.role_update: ("rlup", "Role Update")}

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        role = entry.guild.get_role(entry.target.id)
        if role is None:
            return
        original = self.original_values(entry, dict(entry.before))
        kwargs = {
            name: original[name]
            for name in ("name", "permissions", "color", "hoist", "mentionable")
            if original.get(name) is not None
        }
        if kwargs:
            await role.edit(**kwargs, reason=reason)
