import discord
from discord.ext import commands
import asyncio
from ._base import AntiNukeBase

class AntiBan(AntiNukeBase):
    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        entry = await self.get_unwhitelisted_entry(guild, discord.AuditLogAction.ban, "ban", "member_ban", target_id=user.id)
        if not entry:
            return
        for _ in range(3):
            try:
                await guild.ban(entry.user, reason="Member Ban | Unwhitelisted User")
                await guild.unban(user, reason="Reverting ban by unwhitelisted user")
                return
            except discord.Forbidden:
                return
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.response.headers.get("Retry-After")
                    await asyncio.sleep(float(retry_after) if retry_after else 1)
            except Exception:
                return
