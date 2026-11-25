import discord
from discord.ext import commands
import asyncio
from ._base import AntiNukeBase

class AntiGuildUpdate(AntiNukeBase):
    @commands.Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild):
        entry = await self.get_unwhitelisted_entry(before, discord.AuditLogAction.guild_update, "serverup", "guild_update")
        if not entry:
            return
        if await self.ban_executor(after, entry.user, "Guild Update | Unwhitelisted User"):
            await self.revert_guild_changes(before, after)

    async def revert_guild_changes(self, before: discord.Guild, after: discord.Guild, retries: int = 2):
        for _ in range(retries):
            try:
                kwargs = {}
                if before.name != after.name:
                    kwargs["name"] = before.name
                if before.icon != after.icon:
                    kwargs["icon"] = await before.icon.read() if before.icon else None
                if before.splash != after.splash:
                    kwargs["splash"] = await before.splash.read() if before.splash else None
                if before.banner != after.banner:
                    kwargs["banner"] = await before.banner.read() if before.banner else None
                if kwargs:
                    await after.edit(**kwargs, reason="Guild Update | Unwhitelisted User")
                return
            except discord.Forbidden:
                return
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.response.headers.get("Retry-After")
                    await asyncio.sleep(float(retry_after) if retry_after else 1)
            except Exception:
                return
