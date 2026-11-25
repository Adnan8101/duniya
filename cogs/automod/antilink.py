import discord
from discord.ext import commands
import re
from datetime import timedelta
from ._base import AutomodBase

class AntiLink(AutomodBase):
    feature_name = "Anti Link"
    action_label = "Posting Links"
    reason_label = "Posted a link"

    def __init__(self, bot):
        super().__init__(bot)
        self.link_pattern = re.compile(r"https?://\S+")
        self.invite_pattern = re.compile(r"(https?://)?(www\.)?(discord\.(gg|io|me|li)|discordapp\.com/invite)/\S+")
        self.gif_pattern = re.compile(r"(\.gif$|^https://(tenor\.com|giphy\.com/gifs|cdn\.discordapp\.com|media\.discordapp\.net))")
        self.spotify_pattern = re.compile(r"^https://open\.spotify\.com/track/\S+")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if self.is_exempt(message):
            return
        content = message.content
        if not self.link_pattern.search(content):
            return
        if self.invite_pattern.search(content) or self.gif_pattern.search(content) or self.spotify_pattern.search(content):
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
    await bot.add_cog(AntiLink(bot))
