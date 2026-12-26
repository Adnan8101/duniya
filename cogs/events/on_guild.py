from discord.ext import commands
from core import Bot, Cog
import discord
import logging
from utils.emojis import E
from utils.config import log_channel as get_log_channel
from core.v2 import V2

logging.basicConfig(
    level=logging.INFO,
    format="\x1b[38;5;197m[\x1b[0m%(asctime)s\x1b[38;5;197m]\x1b[0m -> \x1b[38;5;197m%(message)s\x1b[0m",
    datefmt="%H:%M:%S",
)

class Guild(Cog):
    def __init__(self, client: Bot):
        self.client = client

    def _build_guild_embed(self, guild: discord.Guild, author_name: str, footer_text: str, with_icons: bool = True) -> discord.Embed:
        channels = len(set(self.client.get_all_channels()))
        humans = sum(1 for m in guild.members if not m.bot)
        bots = sum(1 for m in guild.members if m.bot)
        embed = discord.Embed(title=f"{guild.name}'s Information", color=0x000000, timestamp=discord.utils.utcnow())
        embed.set_author(name=author_name)
        embed.set_footer(text=footer_text)
        embed.add_field(
            name="**__About__**",
            value=(
                f"**Name : ** {guild.name}\n**ID :** {guild.id}\n"
                f"**Owner {E.DIAMOND} :** {guild.owner} (<@{guild.owner_id}>)\n"
                f"**Created At : ** {guild.created_at.month}/{guild.created_at.day}/{guild.created_at.year}\n"
                f"**Members :** {len(guild.members)}"
            ),
            inline=False,
        )
        embed.add_field(name="**__Description__**", value=guild.description or "No description", inline=False)
        embed.add_field(
            name="**__Members__**",
            value=f"Members : {len(guild.members)}\nHumans : {humans}\nBots : {bots}",
            inline=False,
        )
        embed.add_field(
            name="**__Channels__**",
            value=(
                f"Categories : {len(guild.categories)}\nText Channels : {len(guild.text_channels)}\n"
                f"Voice Channels : {len(guild.voice_channels)}\nThreads : {len(guild.threads)}"
            ),
            inline=False,
        )
        embed.add_field(
            name="__Bot Stats:__",
            value=f"Servers: `{len(self.client.guilds)}`\nUsers: `{len(self.client.users)}`\nChannels: `{channels}`",
            inline=False,
        )
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        return embed

    @commands.Cog.listener(name="on_guild_join")
    async def on_guild_join(self, guild: discord.Guild):
        try:
            if not guild.chunked:
                await guild.chunk()
        except Exception as e:
            logging.error(f"Error chunking {guild.id} in on_guild_join: {e}")
        try:
            ch = get_log_channel(self.client)
            if not ch:
                return
            try:
                rope = [inv for inv in await guild.invites() if inv.max_age == 0 and inv.max_uses == 0]
            except discord.HTTPException:  # needs Manage Server, which the bot may not have
                rope = []
            embed = self._build_guild_embed(guild, "Guild Joined", f"Added in {guild.name}")
            await ch.send(view=V2.with_content(V2.embed_to_v2(embed), f'{rope[0]}' if rope else 'No Pre-Made Invite Found'))
        except Exception as e:
            logging.error(f"Error in on_guild_join: {e}")

    @commands.Cog.listener(name="on_guild_remove")
    async def on_guild_remove(self, guild: discord.Guild):
        try:
            ch = get_log_channel(self.client)
            if ch:
                embed = self._build_guild_embed(guild, "Guild Removed", guild.name, with_icons=False)
                await ch.send(view=V2.embed_to_v2(embed))
        except Exception as e:
            logging.error(f"Error in on_guild_remove: {e}")

async def setup(bot: Bot):
    await bot.add_cog(Guild(bot))
