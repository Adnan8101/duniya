import discord
from ._base import AntiNukeBase

class AntiBotAdd(AntiNukeBase):
    actions = {discord.AuditLogAction.bot_add: ("botadd", "Bot Add")}

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        await self.ban_executor(entry.guild, entry.target.id, reason)
