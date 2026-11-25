import discord
from discord.ext import commands
import asyncio
from ._base import AntiNukeBase

class AntiChannelUpdate(AntiNukeBase):
    @commands.Cog.listener()
    async def on_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel):
        guild = before.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.channel_update, "chup", "channel_update", target_id=before.id)
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Channel Update | Unwhitelisted User")
        for _ in range(2):
            try:
                await after.edit(
                    name=before.name,
                    topic=getattr(before, "topic", None),
                    nsfw=getattr(before, "nsfw", False),
                    category=before.category,
                    slowmode_delay=getattr(before, "slowmode_delay", None),
                    type=before.type,
                    overwrites=before.overwrites,
                    reason="Channel Update | Unwhitelisted User",
                )
                break
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.response.headers.get("Retry-After")
                    await asyncio.sleep(float(retry_after) if retry_after else 1)
            except Exception:
                break
