import discord
from discord.ext import commands
import re
from datetime import timedelta
from ._base import AutomodBase

class AntiInvite(AutomodBase):
    feature_name = "Anti NSFW Link"
    action_label = "Posting Invite Links"
    reason_label = "Posted an invite link"

    def __init__(self, bot):
        super().__init__(bot)
        self.invite_pattern = re.compile(r"(https?://)?(www\.)?(discord\.gg|discordapp\.com/invite|discord\.com/invite)/\S+")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if self.is_exempt(message):
            return
        match = self.invite_pattern.search(message.content)
        if not match:
            return
        ctx_data = await self.get_automod_context(message.guild.id, message.author, message.channel.id)
        if not ctx_data:
            return
        invite_code = match.group(0).split("/")[-1]
        try:
            guild_invites = await message.guild.invites()
            if any(invite.code == invite_code for invite in guild_invites):
                return
        except Exception:
            pass
        punishment, log_channel_id = ctx_data
        await self.execute_punishment(
            message,
            punishment,
            log_channel_id,
            mute_duration=timedelta(minutes=12),
        )

async def setup(bot):
    await bot.add_cog(AntiInvite(bot))
