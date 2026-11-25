import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiWebhookDelete(AntiNukeBase):
    @commands.Cog.listener()
    async def on_webhooks_update(self, channel: discord.abc.GuildChannel):
        guild = channel.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.webhook_delete, "mngweb", "webhook_delete", max_age=30)
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Webhook Delete | Unwhitelisted User")
