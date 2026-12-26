from __future__ import annotations
from discord.ext import commands
from discord import ui
import discord
from core import Cog, Bot, Context
from utils.Tools import *
from core.v2 import V2

class GuildProfile(Cog):

    def __init__(self, bot: Bot):
        self.bot = bot

    async def cog_check(self, ctx: Context) -> bool:
        return await blacklist_check().predicate(ctx) and await ignore_check().predicate(ctx)

    @commands.command(
        name="setguildavatar",
        help="Set the bot's avatar for this server only",
        aliases=["setguildpfp"]
    )
    @commands.has_permissions(administrator=True)
    async def setguildavatar(self, ctx: Context):

        if not ctx.message.attachments:
            return await ctx.send(view=V2.simple("Please attach an image while using this command."))

        attachment = ctx.message.attachments[0]

        if not attachment.content_type or not attachment.content_type.startswith('image/'):
            return await ctx.send(view=V2.simple("Please attach a valid image file."))

        try:
            avatar_bytes = await attachment.read()

            await ctx.guild.me.edit(avatar=avatar_bytes)

            container = ui.Container(accent_color=None)
            container.add_item(
                ui.TextDisplay("Bot's guild avatar has been updated successfully.")
            )

            await ctx.send(view=ui.LayoutView().add_item(container))

        except discord.HTTPException as e:
            await ctx.send(view=V2.simple(f"Failed to update avatar: {str(e)}"))
        except Exception as e:
            await ctx.send(view=V2.simple(f"An error occurred: {str(e)}"))

    @commands.command(
        name="setguildbanner",
        help="Set the bot's banner for this server only"
    )
    @commands.has_permissions(administrator=True)
    async def setguildbanner(self, ctx: Context):

        if not ctx.message.attachments:
            return await ctx.send(view=V2.simple("Please attach an image while using this command."))

        attachment = ctx.message.attachments[0]

        if not attachment.content_type or not attachment.content_type.startswith('image/'):
            return await ctx.send(view=V2.simple("Please attach a valid image file."))

        try:
            banner_bytes = await attachment.read()

            await ctx.guild.me.edit(banner=banner_bytes)

            container = ui.Container(accent_color=None)
            container.add_item(
                ui.TextDisplay("Bot's guild banner has been updated successfully.")
            )

            await ctx.send(view=ui.LayoutView().add_item(container))

        except discord.HTTPException as e:
            await ctx.send(view=V2.simple(f"Failed to update banner: {str(e)}"))
        except Exception as e:
            await ctx.send(view=V2.simple(f"An error occurred: {str(e)}"))

    @commands.command(
        name="setguildbio",
        help="Set the bot's bio for this server only"
    )
    @commands.has_permissions(administrator=True)
    async def setguildbio(self, ctx: Context, *, bio: str):

        if len(bio) > 190:
            return await ctx.send(view=V2.simple("Bio must be 190 characters or less."))

        try:
            await ctx.guild.me.edit(bio=bio)

            container = ui.Container(accent_color=None)
            container.add_item(
                ui.TextDisplay("Bot's guild bio has been updated successfully.")
            )

            await ctx.send(view=ui.LayoutView().add_item(container))

        except discord.HTTPException as e:
            await ctx.send(view=V2.simple(f"Failed to update bio: {str(e)}"))
        except Exception as e:
            await ctx.send(view=V2.simple(f"An error occurred: {str(e)}"))

    @commands.command(
        name="setguildname",
        help="Set the bot's nickname for this server only",
        aliases=["setguildnick", "setguildnickname"]
    )
    @commands.has_permissions(administrator=True)
    async def setguildname(self, ctx: Context, *, nickname: str):

        if len(nickname) > 32:
            return await ctx.send(view=V2.simple("Nickname must be 32 characters or less."))

        try:
            await ctx.guild.me.edit(nick=nickname)

            container = ui.Container(accent_color=None)
            container.add_item(
                ui.TextDisplay(f"Bot's guild nickname has been set to: {nickname}")
            )

            await ctx.send(view=ui.LayoutView().add_item(container))

        except discord.HTTPException as e:
            await ctx.send(view=V2.simple(f"Failed to update nickname: {str(e)}"))
        except Exception as e:
            await ctx.send(view=V2.simple(f"An error occurred: {str(e)}"))

    @commands.command(
        name="setguildclear",
        help="Reset the bot's guild profile to default (avatar, banner, bio, nickname)",
        aliases=["clearguildprofile", "resetguildprofile"]
    )
    @commands.has_permissions(administrator=True)
    async def setguildclear(self, ctx: Context):

        try:
            await ctx.guild.me.edit(avatar=None, banner=None, bio=None, nick=None)

            container = ui.Container(accent_color=None)
            container.add_item(
                ui.TextDisplay("Bot's guild profile has been reset to default successfully.")
            )

            await ctx.send(view=ui.LayoutView().add_item(container))

        except discord.HTTPException as e:
            await ctx.send(view=V2.simple(f"Failed to reset profile: {str(e)}"))
        except Exception as e:
            await ctx.send(view=V2.simple(f"An error occurred: {str(e)}"))
