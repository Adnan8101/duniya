import discord
from discord.ext import commands
import datetime
from utils.logger import logger
from ._base import AntiNukeBase, BAN_MEMORY, recall, remember

class AntiEveryone(AntiNukeBase):
    def __init__(self, bot):
        super().__init__(bot)
        self._timed_out = {}

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or not message.mention_everyone:
            return
        if await self.is_exempt(message.guild, message.author.id, "meneve"):
            return
        try:
            await message.delete()
        except discord.NotFound:
            pass
        except discord.HTTPException as e:
            logger.warning("ANTINUKE", f"Could not delete an everyone ping in {message.guild.name} ({message.guild.id}): {e}")
        if isinstance(message.author, discord.Member):
            await self.timeout_user(message.author)

    async def timeout_user(self, user: discord.Member):
        key = (user.guild.id, user.id)
        if recall(self._timed_out, key, BAN_MEMORY):
            return
        remember(self._timed_out, key, True, BAN_MEMORY)
        try:
            await user.edit(timed_out_until=discord.utils.utcnow() + datetime.timedelta(minutes=60), reason="Mentioning Everyone/Here | Unwhitelisted User")
        except discord.HTTPException as e:
            logger.warning("ANTINUKE", f"Could not time out {user.id} in {user.guild.name} ({user.guild.id}) for an everyone ping (Discord does not allow it for administrators): {e}")
