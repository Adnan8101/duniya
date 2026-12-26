import discord
from discord.ext import commands
import re
from datetime import timedelta
from ._base import AutomodBase

class AntiEmojiSpam(AutomodBase):
    feature_name = "Anti Emoji Spam"
    action_label = "Emoji Spam"
    reason_label = "Automod Anti-Emoji Spam"

    def __init__(self, bot):
        super().__init__(bot)
        self.emoji_threshold = 5
        self.emoji_regex = re.compile(
            r"<a?:[a-zA-Z0-9_]+:[0-9]+>|"
            r"([\U0001F600-\U0001F64F]|"
            r"[\U0001F300-\U0001F5FF]|"
            r"[\U0001F680-\U0001F6FF]|"
            r"[\U0001F700-\U0001F77F]|"
            r"[\U0001F780-\U0001F7FF]|"
            r"[\U0001F800-\U0001F8FF]|"
            r"[\U0001F900-\U0001F9FF]|"
            r"[\U0001FA00-\U0001FAFF]|"
            r"[\U00002700-\U000027BF]|"
            r"[\U0001F1E6-\U0001F1FF]{2}|"
            r"[\U0001F004-\U0001F0CF]|"
            r"[\U00002B05-\U00002B07]|"
            r"[\U00002934-\U00002935]|"
            r"[\U00002190-\U000021FF])"
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if self.is_exempt(message):
            return
        if len(self.emoji_regex.findall(message.content)) <= self.emoji_threshold:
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
    await bot.add_cog(AntiEmojiSpam(bot))
