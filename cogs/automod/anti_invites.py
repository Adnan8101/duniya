import discord
from discord.ext import commands
import re
from datetime import timedelta
from ._base import AutomodBase

class AntiInvite(AutomodBase):
    feature_name = "Anti invites"
    action_label = "Posting Invite Links"
    reason_label = "Posted an invite link"

    def __init__(self, bot):
        super().__init__(bot)
        self.invite_pattern = re.compile(
            r"(?<![\w-])(?:discord\.(?:gg|io|me|li)|discord(?:app)?\.com/invite)/(?:invite/)?([\w-]+)", re.IGNORECASE
        )

    async def is_own_invite(self, guild: discord.Guild, code: str) -> bool:
        """Only asked when the bot may not list the server's invites."""
        try:
            invite = await self.bot.fetch_invite(code)
            return invite.guild is not None and invite.guild.id == guild.id
        except discord.HTTPException:
            return False

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if self.is_exempt(message):
            return
        codes = {match.group(1) for match in self.invite_pattern.finditer(message.content)}
        if not codes:
            return
        ctx_data = await self.get_automod_context(message.guild.id, message.author, message.channel.id)
        if not ctx_data:
            return
        guild = message.guild
        vanity = (guild.vanity_url_code or "").lower()
        codes = {code for code in codes if code.lower() != vanity}
        if codes:
            try:
                codes -= {invite.code for invite in await guild.invites()}
            except discord.HTTPException:
                for code in codes:
                    if not await self.is_own_invite(guild, code):
                        break
                else:
                    return
        if not codes:
            return
        punishment, log_channel_id = ctx_data
        await self.execute_punishment(
            message,
            punishment,
            log_channel_id,
            mute_duration=timedelta(minutes=12),
        )

async def setup(bot):
    await bot.add_cog(AntiInvite(bot))
