import discord
from discord.ext import commands
import re
from urllib.parse import urlsplit
from datetime import timedelta
from ._base import AutomodBase

class AntiLink(AutomodBase):
    feature_name = "Anti Link"
    action_label = "Posting Links"
    reason_label = "Posted a link"

    def __init__(self, bot):
        super().__init__(bot)
        self.link_pattern = re.compile(r"https?://[^\s<>()\[\]|]+", re.IGNORECASE)

    @staticmethod
    def is_allowed(url: str) -> bool:
        """Server invites (Anti invites judges those), GIFs, Discord uploads and Spotify tracks."""
        if "\\" in url:  # browsers read this as "/", so the real host is not the one parsed here
            return False
        try:
            parts = urlsplit(url.rstrip(".,!?;:*_~`'\""))
            host = (parts.hostname or "").removeprefix("www.")
        except ValueError:
            return False
        path = parts.path.lower()
        if host in ("discord.gg", "discord.io", "discord.me", "discord.li", "cdn.discordapp.com", "media.discordapp.net"):
            return True
        if host in ("discord.com", "discordapp.com"):
            return path.startswith("/invite/")
        if host == "tenor.com" or host.endswith((".tenor.com", ".giphy.com")):
            return True
        if host == "giphy.com":
            return path.startswith("/gifs")
        if host == "open.spotify.com":
            return "/track/" in path
        return path.endswith(".gif")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if self.is_exempt(message):
            return
        # Judge every link on its own: an allowed one must not excuse the others.
        if all(self.is_allowed(url) for url in self.link_pattern.findall(message.content)):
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
