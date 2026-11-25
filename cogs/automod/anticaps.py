import discord
from discord.ext import commands
from datetime import timedelta
from ._base import AutomodBase

class AntiCaps(AutomodBase):
    feature_name = "Anti Caps"
    action_label = "Excessive Caps"
    reason_label = "Excessive Caps"

    def __init__(self, bot):
        super().__init__(bot)
        self.caps_threshold = 70

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if len(message.content) < 45 or self.is_exempt(message):
            return
        alpha_chars = [c for c in message.content if c.isalpha()]
        if not alpha_chars:
            return
        caps_ratio = (sum(1 for c in alpha_chars if c.isupper()) / len(alpha_chars)) * 100
        if caps_ratio <= self.caps_threshold:
            return
        ctx_data = await self.get_automod_context(message.guild.id, message.author, message.channel.id)
        if not ctx_data:
            return
        punishment, log_channel_id = ctx_data
        await self.execute_punishment(
            message,
            punishment,
            log_channel_id,
            mute_duration=timedelta(minutes=1),
        )

async def setup(bot):
    await bot.add_cog(AntiCaps(bot))
