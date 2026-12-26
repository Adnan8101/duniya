import discord
from ._base import AntiNukeBase

DANGEROUS_PERMS = (
    "ban_members", "kick_members", "administrator", "manage_channels",
    "manage_guild", "manage_roles", "mention_everyone", "manage_webhooks",
)

class AntiMemberUpdate(AntiNukeBase):
    actions = {discord.AuditLogAction.member_role_update: ("memup", "Member Role Update with Dangerous Permissions")}

    async def applies(self, entry: discord.AuditLogEntry) -> bool:
        for added in getattr(entry.after, "roles", None) or []:
            role = await self.wait_for(lambda: entry.guild.get_role(added.id), 1)
            if role and any(getattr(role.permissions, p, False) for p in DANGEROUS_PERMS):
                return True
        return False

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        member = entry.guild.get_member(entry.target.id)
        if member:
            await member.remove_roles(*entry.after.roles, reason="Member Role Update | Unwhitelisted User")
