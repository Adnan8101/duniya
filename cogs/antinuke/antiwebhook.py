import discord
from ._base import AntiNukeBase

class AntiWebhookUpdate(AntiNukeBase):
    actions = {discord.AuditLogAction.webhook_update: ("mngweb", "Webhook Update")}

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        webhook = await self.bot.fetch_webhook(entry.target.id)
        await webhook.delete(reason=reason)
