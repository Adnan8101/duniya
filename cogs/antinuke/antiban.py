import discord
from ._base import AntiNukeBase

class AntiBan(AntiNukeBase):
    actions = {discord.AuditLogAction.ban: ("ban", "Member Ban")}

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        await entry.guild.unban(discord.Object(id=entry.target.id), reason="Reverting ban by unwhitelisted user")
