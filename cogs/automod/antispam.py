import discord
from discord.ext import commands
from datetime import timedelta
from ._base import AutomodBase

class AntiSpam(AutomodBase):
    feature_name = "Anti Spam"
    action_label = "Spamming"
    reason_label = "Automod Anti-Spam"
    checks_edits = False

    def __init__(self, bot):
        super().__init__(bot)
        self.spam_threshold = 5
        self.time_window = 10
        self.recent_messages = {}  # (guild id, user id) -> times

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if self.is_exempt(message):
            return
        ctx_data = await self.get_automod_context(message.guild.id, message.author, message.channel.id)
        if not ctx_data:
            return
        now = message.created_at.timestamp()
        if len(self.recent_messages) > 5000:
            self.recent_messages = {k: t for k, t in self.recent_messages.items() if now - t[-1] < self.time_window}
        key = (message.guild.id, message.author.id)
        user_messages = [t for t in self.recent_messages.get(key, []) if now - t < self.time_window]
        user_messages.append(now)
        self.recent_messages[key] = user_messages
        if len(user_messages) <= self.spam_threshold:
            return
        del self.recent_messages[key]  # punish once, then start counting again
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
