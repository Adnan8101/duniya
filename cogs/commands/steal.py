import discord
from discord.ext import commands
from discord.ui import View
import aiohttp
from io import BytesIO
import re
from utils.Tools import *
from core.v2 import V2

class Steal(commands.Cog):
    EMOJI = re.compile(r"<a?:\w+:\d+>")

    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(name="steal", help="Steal an emoji or sticker", usage="steal <emoji>", aliases=["eadd"], with_app_command=True)
    @blacklist_check()
    @ignore_check()
    @commands.cooldown(1, 3, commands.BucketType.user)
    @commands.has_permissions(manage_emojis=True)
    async def steal(self, ctx, emote=None):
        if ctx.message.reference:
            ref_message = await ctx.channel.fetch_message(ctx.message.reference.message_id)
            attachments = ref_message.attachments
            stickers = ref_message.stickers
            emojis = self.EMOJI.findall(ref_message.content)
            if attachments or stickers or emojis:
                await self.create_buttons(ctx, attachments, stickers, emojis)
                return
        if emote:
            for emoji in self.EMOJI.findall(emote) or [emote]:
                await self.process_emoji(ctx, emoji)
        else:
            await ctx.send(view=V2.simple('No emoji or sticker found', title='Steal', color=0))

    async def _download(self, url: str) -> bytes:
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    raise ValueError(f"could not download the image (HTTP {resp.status})")
                return await resp.read()

    async def process_emoji(self, ctx, emote: str):
        try:
            if self.EMOJI.fullmatch(emote):
                parts = emote.split(":")
                anim = parts[0] == "<a"
                name = parts[1]
                emoji_id = parts[2][:-1]
                ext = "gif" if anim else "png"
                url = f"https://cdn.discordapp.com/emojis/{emoji_id}.{ext}"
                await self.add_emoji(ctx, url, name, animated=anim)
            else:
                await ctx.send(view=V2.simple('Invalid emoji', title='Steal', color=0))
        except Exception as e:
            await ctx.send(view=V2.simple(f'Failed to add emoji: {e}', title='Steal', color=0))

    async def add_emoji(self, ctx, url: str, name: str, animated: bool):
        try:
            if not self.has_emoji_slot(ctx.guild, animated):
                return await ctx.send(view=V2.simple('No more emoji slots available', title='Steal', color=3092790))
            sanitized_name = self.sanitize_name(name)
            img = await self._download(url)
            emote = await ctx.guild.create_custom_emoji(name=sanitized_name, image=img)
            await ctx.send(view=V2.simple(f'Added emoji "**{emote}**"!', title='Steal', color=0))
        except Exception as e:
            await ctx.send(view=V2.simple(f'Failed to add emoji: {e}', title='Steal', color=3092790))

    async def add_sticker(self, ctx, url: str, name: str):
        try:
            if len(ctx.guild.stickers) >= self.get_max_sticker_count(ctx.guild):
                return await ctx.send(view=V2.simple('No more sticker slots available', title='Steal', color=0))
            sanitized_name = self.sanitize_name(name)
            img = BytesIO(await self._download(url))
            await ctx.guild.create_sticker(name=sanitized_name, description="Added by bot", file=discord.File(img, filename="sticker.png"), emoji="⭐")
            await ctx.send(view=V2.simple(f'Added sticker "**{sanitized_name}**"!', title='Steal', color=0))
        except Exception as e:
            await ctx.send(view=V2.simple(f'Failed to add sticker: {e}', title='Steal', color=0))

    def sanitize_name(self, name: str) -> str:
        return re.sub(r"[^a-zA-Z0-9_]", "_", name)[:32]

    def has_emoji_slot(self, guild: discord.Guild, animated: bool) -> bool:
        normal_count = sum(1 for e in guild.emojis if not e.animated)
        anim_count = sum(1 for e in guild.emojis if e.animated)
        max_normal, max_animated = self.get_max_emoji_count(guild)
        return anim_count < max_animated if animated else normal_count < max_normal

    def get_max_emoji_count(self, guild: discord.Guild):
        limits = {3: (250, 250), 2: (150, 150), 1: (100, 100)}
        return limits.get(guild.premium_tier, (50, 50))

    def get_max_sticker_count(self, guild: discord.Guild) -> int:
        limits = {3: 60, 2: 30, 1: 15}
        return limits.get(guild.premium_tier, 5)

    async def create_buttons(self, ctx, attachments, stickers, emojis):
        cog = self

        class StealView(View):
            def __init__(self):
                super().__init__()

            @discord.ui.button(label="Steal as Emoji", style=discord.ButtonStyle.primary)
            async def steal_as_emoji(self, interaction: discord.Interaction, button: discord.ui.Button):
                if interaction.user.id != ctx.author.id:
                    return await interaction.response.send_message(view=V2.simple("This interaction is not for you."), ephemeral=True)
                await interaction.response.defer()
                for sticker in stickers:
                    if sticker.format in (discord.StickerFormatType.png, discord.StickerFormatType.apng, discord.StickerFormatType.lottie):
                        await cog.add_emoji(ctx, sticker.url, sticker.name.replace(" ", "_"), animated=(sticker.format == discord.StickerFormatType.apng))
                    else:
                        await ctx.send(view=V2.simple(f'Unsupported sticker format for {sticker.name}', title='Steal', color=0))
                for attachment in attachments:
                    await cog.add_emoji(ctx, attachment.url, attachment.filename.split(".")[0].replace(" ", "_"), animated=False)
                for emote in emojis:
                    await cog.process_emoji(ctx, emote)

            @discord.ui.button(label="Steal as Sticker", style=discord.ButtonStyle.success)
            async def steal_as_sticker(self, interaction: discord.Interaction, button: discord.ui.Button):
                if interaction.user.id != ctx.author.id:
                    return await interaction.response.send_message(view=V2.simple("This interaction is not for you."), ephemeral=True)
                await interaction.response.defer()
                for sticker in stickers:
                    await cog.add_sticker(ctx, sticker.url, sticker.name)
                for attachment in attachments:
                    await cog.add_sticker(ctx, attachment.url, attachment.filename.split(".")[0])
                for emote in emojis:
                    parts = emote.split(":")
                    ext = "gif" if parts[0] == "<a" else "png"
                    url = f"https://cdn.discordapp.com/emojis/{parts[2][:-1]}.{ext}"
                    await cog.add_sticker(ctx, url, parts[1])

        embed = discord.Embed(description="Choose what to steal:", color=0x000000)
        if attachments:
            embed.set_image(url=attachments[0].url)
        elif stickers:
            embed.set_image(url=stickers[0].url)
        elif emojis:
            emoji_id = emojis[0].split(":")[2][:-1]
            embed.set_image(url=f"https://cdn.discordapp.com/emojis/{emoji_id}.png")
        await ctx.send(view=V2.from_view(embed, StealView()))

async def setup(bot):
    await bot.add_cog(Steal(bot))
