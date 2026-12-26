import discord
from ._base import AntiNukeBase

class AntiUnban(AntiNukeBase):
    actions = {discord.AuditLogAction.unban: ("ban", "Member Unban")}

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        await entry.guild.ban(discord.Object(id=entry.target.id), reason="Reverting Unban | Unwhitelisted User")
