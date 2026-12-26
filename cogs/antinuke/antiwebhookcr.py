import discord
from ._base import AntiNukeBase

class AntiWebhookCreate(AntiNukeBase):
    actions = {discord.AuditLogAction.webhook_create: ("mngweb", "Webhook Create")}

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        webhook = await self.bot.fetch_webhook(entry.target.id)
        await webhook.delete(reason=reason)
