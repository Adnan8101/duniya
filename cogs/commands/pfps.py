import discord
from discord.ext import commands
from discord import ui
import random
import json
import asyncio
from utils.logger import logger
from utils.Tools import *

class ProfilePictures(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.anime_pfps = []
        self.male_pfps = []
        self.female_pfps = []
        self.matching_pfps = []
        self.load_pfps()

    def load_pfps(self):
        for attr, path in (("anime_pfps", "pfps/anime.json"), ("male_pfps", "pfps/males.json"), ("female_pfps", "pfps/females.json")):
            try:
                with open(path, "r") as f:
                    setattr(self, attr, json.load(f))
            except Exception as e:
                logger.error("PFPS", f"Error loading {path}: {e}")
        try:
            with open("pfps/matching.json", "r") as f:
                raw_data = json.load(f)
                self.matching_pfps = [pair for pair in raw_data if isinstance(pair, list) and len(pair) >= 2]
        except Exception as e:
            logger.error("PFPS", f"Error loading matching.json: {e}")

    async def _paginate_pfps(self, ctx, title: str, pool: list, is_pair: bool = False):
        if not pool:
            return await ctx.send(f"No {title.lower()} available.")
        shuffled = random.sample(pool, len(pool))
        current_index = 0

        def create_view(index: int):
            layout_view = ui.LayoutView(timeout=300.0)
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"# {title}"))
            container.add_item(ui.Separator())
            gallery = ui.MediaGallery()
            if is_pair:
                pair = shuffled[index]
                if isinstance(pair, list) and len(pair) >= 2:
                    gallery.add_item(media=pair[0])
                    gallery.add_item(media=pair[1])
            else:
                gallery.add_item(media=shuffled[index])
            if gallery.items:
                container.add_item(gallery)
            else:
                container.add_item(ui.TextDisplay("*Could not load this pair. Please try the next one.*"))
            container.add_item(ui.Separator())
            container.add_item(
                ui.ActionRow(
                    ui.Button(label="", emoji="<:SageDoubleArrowLeft:1385846432535412758>", custom_id="pfp_first", style=discord.ButtonStyle.secondary),
                    ui.Button(label="", emoji="<:arrow_left:1385846548625363117>", custom_id="pfp_prev", style=discord.ButtonStyle.secondary),
                    ui.Button(label="", emoji="<:arrow_right:1385846525204103252>", custom_id="pfp_next", style=discord.ButtonStyle.secondary),
                    ui.Button(label="", emoji="<:SageDoubleArrowRight:1385846409902948362>", custom_id="pfp_last", style=discord.ButtonStyle.secondary),
                )
            )
            layout_view.add_item(container)
            return layout_view

        msg = await ctx.send(view=create_view(current_index))

        def check(inter: discord.Interaction):
            return inter.user.id == ctx.author.id and inter.message and inter.message.id == msg.id

        while True:
            try:
                interaction = await self.bot.wait_for("interaction", timeout=300.0, check=check)
                cid = interaction.data.get("custom_id")
                if cid == "pfp_first":
                    current_index = 0
                elif cid == "pfp_prev":
                    current_index = (current_index - 1) % len(shuffled)
                elif cid == "pfp_next":
                    current_index = (current_index + 1) % len(shuffled)
                elif cid == "pfp_last":
                    current_index = len(shuffled) - 1
                await interaction.response.edit_message(view=create_view(current_index))
            except Exception:
                try:
                    expired_view = ui.LayoutView()
                    expired_container = ui.Container(accent_color=None)
                    expired_container.add_item(ui.TextDisplay("# Container Expired\nPlease use the command again"))
                    expired_view.add_item(expired_container)
                    await msg.edit(view=expired_view)
                except Exception:
                    pass
                break

    @commands.group(name="pfp", aliases=["pfps"])
    @blacklist_check()
    @ignore_check()
    async def pfp(self, ctx):
        if ctx.invoked_subcommand is None:
            await ctx.send_help(ctx.command)

    @pfp.command(name="anime")
    @blacklist_check()
    @ignore_check()
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def anime(self, ctx):
        await self._paginate_pfps(ctx, "Anime Profile Pictures", self.anime_pfps)

    @pfp.command(name="male")
    @blacklist_check()
    @ignore_check()
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def male(self, ctx):
        await self._paginate_pfps(ctx, "Male Profile Pictures", self.male_pfps)

    @pfp.command(name="female")
    @blacklist_check()
    @ignore_check()
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def female(self, ctx):
        await self._paginate_pfps(ctx, "Female Profile Pictures", self.female_pfps)

    @pfp.command(name="matching")
    @blacklist_check()
    @ignore_check()
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def matching(self, ctx):
        await self._paginate_pfps(ctx, "Matching Profile Pictures", self.matching_pfps, is_pair=True)

async def setup(bot):
    await bot.add_cog(ProfilePictures(bot))
