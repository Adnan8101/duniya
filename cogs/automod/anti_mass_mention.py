import discord
from discord.ext import commands
from datetime import timedelta
from ._base import AutomodBase

class AntiMassMention(AutomodBase):
    feature_name = "Anti Mass Mention"
    action_label = "Mass Mentioning"
    reason_label = "Mass Mention"
    checks_edits = False  # an edit does not ping anyone

    def __init__(self, bot):
        super().__init__(bot)
        self.mass_mention_threshold = 5

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if self.is_exempt(message):
            return
        if len(message.mentions) < self.mass_mention_threshold:
            return
        ctx_data = await self.get_automod_context(message.guild.id, message.author, message.channel.id)
        if not ctx_data:
            return
        punishment, log_channel_id = ctx_data
        await self.execute_punishment(
            message,
            punishment,
            log_channel_id,
            mute_duration=timedelta(minutes=3),
        )

async def setup(bot):
    await bot.add_cog(AntiMassMention(bot))
