import discord
from discord.ext import commands
from ._base import AntiNukeBase

class AntiIntegration(AntiNukeBase):
    @commands.Cog.listener()
    async def on_guild_integrations_update(self, guild: discord.Guild):
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.integration_create, "mngweb", "integration_create")
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Integration Create | Unwhitelisted User")
