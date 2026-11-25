import discord
from discord.ext import commands
import asyncio
from ._base import AntiNukeBase

class AntiChannelDelete(AntiNukeBase):
    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        guild = channel.guild
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.channel_delete, "chdl", "channel_delete", target_id=channel.id, max_requests=2)
        if not entry:
            return
        await self.ban_executor(guild, entry.user, "Channel Delete | Unwhitelisted User")
        for _ in range(2):
            try:
                new_channel = await channel.clone(reason="Channel Delete | Unwhitelisted User")
                await new_channel.edit(position=channel.position)
                break
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.response.headers.get("Retry-After")
                    await asyncio.sleep(float(retry_after) if retry_after else 1)
            except Exception:
                break
