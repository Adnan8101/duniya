import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiWebhookCreate(AntiNukeBase):
    @commands.Cog.listener()
    async def on_webhooks_update(self, channel: discord.abc.GuildChannel):
        guild = channel.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.webhook_create, "mngweb", "webhook_create", max_age=30)
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Webhook Create | Unwhitelisted User")
        try:
            webhooks = await channel.webhooks()
            for wh in webhooks:
                if wh.id == getattr(entry.target, "id", None):
                    await wh.delete(reason="Webhook Create | Unwhitelisted User")
                    break
        except Exception:
            pass
