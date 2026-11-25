import discord
from discord.ext import commands
from datetime import timedelta
from ._base import AutomodBase

class AntiSpam(AutomodBase):
    feature_name = "Anti Spam"
    action_label = "Spamming"
    reason_label = "Automod Anti-Spam"

    def __init__(self, bot):
        super().__init__(bot)
        self.spam_threshold = 5
        self.time_window = 10
        self.recent_messages = {}

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if self.is_exempt(message):
            return
        now = message.created_at.timestamp()
        user_messages = [t for t in self.recent_messages.get(message.author.id, []) if now - t < self.time_window]
        user_messages.append(now)
        self.recent_messages[message.author.id] = user_messages
        if len(user_messages) < self.spam_threshold:
            return
        ctx_data = await self.get_automod_context(message.guild.id, message.author, message.channel.id)
        if not ctx_data:
            return
        punishment, log_channel_id = ctx_data
        await self.execute_punishment(
            message,
            punishment,
            log_channel_id,
            delete_msg=False,
            mute_duration=timedelta(minutes=12),
        )

async def setup(bot):
    await bot.add_cog(AntiSpam(bot))
