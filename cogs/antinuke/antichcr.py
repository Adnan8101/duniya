import discord
from ._base import AntiNukeBase

class AntiChannelCreate(AntiNukeBase):
    actions = {discord.AuditLogAction.channel_create: ("chcr", "Channel Create")}

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        self.mark_attacker_item(entry.target.id)
        # By id: the channel may not be cached yet.
        await self.bot.http.delete_channel(entry.target.id, reason=reason)
