import discord
from discord.ext import commands
import asyncio
import datetime
from ._base import AntiNukeBase

class AntiEveryone(AntiNukeBase):
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or not message.mention_everyone:
            return
        guild = message.guild
        if await self.is_blacklisted_guild(guild.id) or not await self.is_antinuke_enabled(guild.id):
            return
        if message.author.id in (guild.owner_id, self.bot.user.id):
            return
        if await self.is_whitelisted(guild.id, message.author.id, "meneve"):
            return
        if not self.can_fetch_audit(guild.id, "mention_everyone", max_requests=5, interval=10, cooldown_duration=300):
            return
        await self.timeout_user(message.author)
        await self.delete_everyone_messages(message.channel)

    async def timeout_user(self, user: discord.Member, retries: int = 3):
        duration = discord.utils.utcnow() + datetime.timedelta(minutes=60)
        for _ in range(retries):
            try:
                await user.edit(timed_out_until=duration, reason="Mentioning Everyone/Here | Unwhitelisted User")
                return
            except discord.Forbidden:
                return
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.response.headers.get("Retry-After")
                    await asyncio.sleep(float(retry_after) if retry_after else 1)
            except Exception:
                return

    async def delete_everyone_messages(self, channel: discord.TextChannel, retries: int = 3):
        for _ in range(retries):
            try:
                async for msg in channel.history(limit=100):
                    if msg.mention_everyone:
                        await msg.delete()
                        await asyncio.sleep(1)
                return
            except discord.Forbidden:
                return
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.response.headers.get("Retry-After")
                    await asyncio.sleep(float(retry_after) if retry_after else 1)
            except Exception:
                return
