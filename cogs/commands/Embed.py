import os
import asyncio
import re
import discord
from discord.ext import commands
from discord.ui import Select, Button
from utils.Tools import *
from utils.emojis import E
from core.v2 import V2


class Embed(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.client = bot

    @commands.hybrid_command(name="embed")
    @blacklist_check()
    @ignore_check()
    @commands.cooldown(1, 7, commands.BucketType.user)
    @commands.has_permissions(manage_messages=True)
    async def _embed(self, ctx):
        msgx = "Example embed. You can customize everything.\n*Respond within 30 seconds to avoid time out.*"

        # The builder state replaces the old discord.Embed object. Every edit
        # re-renders a fresh CV2 container from this state.
        state = {
            "title": "Edit your Embed!",
            "description": "- Select Options what to edit from the below select menu.\n\nMust edit embed title & description to remove these instructions.",
            "fields": [],
            "color": 0x2f3136,
            "thumbnail": None,
            "image": None,
            "footer": None,
            "author": None,
        }
        interaction_user = ctx.author

        def chk(m):
            return m.channel.id == ctx.channel.id and m.author.id == ctx.author.id and not m.author.bot

        def build_layout(controls: bool = True):
            return V2.card(
                title=state["title"],
                description=state["description"],
                fields=state["fields"] or None,
                footer=state["footer"],
                color=state["color"],
                thumbnail=state["thumbnail"],
                image=state["image"],
                author=state["author"],
                select=select if controls else None,
                buttons=[button_send, button_delete] if controls else None,
                timeout=180,
            )

        async def refresh():
            await msg.edit(content=None, view=V2.with_content(build_layout(), msgx))

        async def select_callback(interaction):
            if interaction.user.id != interaction_user.id:
                await interaction.response.send_message(view=V2.simple("Uh oh! That message doesn't belong to you.\nYou must run this command to interact with it."), ephemeral=True)
                return

            await interaction.response.defer()

            value = select.values[0]

            if value == "Title":
                await ctx.send(view=V2.simple("Please enter the **Title of the embed**:"))
                try:
                    tit = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    state["title"] = tit.content
                    await refresh()
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Description":
                await ctx.send(view=V2.simple("Please enter the **Description of the embed**:"))
                try:
                    desc = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    state["description"] = desc.content
                    await refresh()
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Color":
                await ctx.send(view=V2.simple("Please enter the color of the embed as a hexadecimal value (e.g., #FF0000 for red):"))
                try:
                    col = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    state["color"] = int(col.content.strip("#"), 16)
                    await refresh()
                except ValueError:
                    await ctx.send(view=V2.simple("Invalid color format. Please retry with a valid hexadecimal color value."))
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Thumbnail":
                await ctx.send(view=V2.simple("Please enter the **URL of the thumbnail:**"))
                try:
                    thumb = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    if not thumb.content.startswith("http"):
                        raise ValueError("Invalid URL format")
                    state["thumbnail"] = thumb.content
                    await refresh()
                except ValueError as e:
                    await ctx.send(str(e))
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Image":
                await ctx.send(view=V2.simple("Please enter the **URL of the image:**"))
                try:
                    img = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    if not img.content.startswith("http"):
                        raise ValueError("Invalid URL format")
                    state["image"] = img.content
                    await refresh()
                except ValueError as e:
                    await ctx.send(str(e))
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Footer Text":
                await ctx.send(view=V2.simple("Please enter the **text of the footer:**"))
                try:
                    foot = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    state["footer"] = foot.content
                    await refresh()
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Footer Icon":
                await ctx.send(view=V2.simple("Please enter the **URL of the footer icon:**"))
                try:
                    foot_icon = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    if not foot_icon.content.startswith("http"):
                        raise ValueError("Invalid URL format")
                    # CV2 footers are text-only; keep the footer text intact.
                    state["footer"] = state["footer"] or "Footer"
                    await refresh()
                except ValueError as e:
                    await ctx.send(str(e))
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Author Text":
                await ctx.send(view=V2.simple("Please enter the **author text:**"))
                try:
                    auth_text = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    state["author"] = auth_text.content
                    await refresh()
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Author Icon":
                await ctx.send(view=V2.simple("Please enter the **URL of the author icon:**"))
                try:
                    auth_icon = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    if not auth_icon.content.startswith("http"):
                        raise ValueError("Invalid URL format")
                    # CV2 author lines are text-only; keep the author text intact.
                    state["author"] = state["author"] or "Author"
                    await refresh()
                except ValueError as e:
                    await ctx.send(str(e))
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Add Field":
                await ctx.send(view=V2.simple("**Enter Field title:**"))
                try:
                    name = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    await ctx.send(view=V2.simple("**Enter Field value:**"))
                    field_value = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    state["fields"].append((name.content, field_value.content))
                    await refresh()
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))

        select = Select(
            placeholder="Choose an option to edit the Embed",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(label="Title", description="Edit the title of the embed"),
                discord.SelectOption(label="Description", description="Edit the description of the embed"),
                discord.SelectOption(label="Add Field", description="Add a field to the embed"),
                discord.SelectOption(label="Color", description="Edit the color of the embed"),
                discord.SelectOption(label="Thumbnail", description="Edit the thumbnail of the embed"),
                discord.SelectOption(label="Image", description="Edit the image of the embed"),
                discord.SelectOption(label="Footer Text", description="Edit the footer text of the embed"),
                discord.SelectOption(label="Footer Icon", description="Edit the footer icon of the embed"),
                discord.SelectOption(label="Author Text", description="Edit the author text of the embed"),
                discord.SelectOption(label="Author Icon", description="Edit the author icon of the embed"),
            ]
        )
        select.callback = select_callback

        async def send_callback(interaction):
            if interaction.user.id != interaction_user.id:
                await interaction.response.send_message(view=V2.simple("Uh oh! That message doesn't belong to you.\nYou must run this command to interact with it."), ephemeral=True)
                return
            await interaction.response.defer()
            await ctx.send(view=V2.simple("Please mention the **channel** where you want to send this embed:"))
            try:
                tit = await ctx.bot.wait_for("message", timeout=30, check=chk)
                chnl = tit.channel_mentions[0]
                # Post the finished container without the builder controls.
                await chnl.send(view=build_layout(controls=False))
                await ctx.send(view=V2.simple(
                    "Sent the embed message to the mentioned channel",
                    title=f"{E.VERIFIED}Success",
                    color=0x2f3136,
                ))
            except asyncio.TimeoutError:
                await ctx.send(view=V2.simple("Timed Out"))

        async def delete_callback(interaction):
            if interaction.user.id != interaction_user.id:
                await interaction.response.send_message(view=V2.simple("Uh oh! That message doesn't belong to you.\nYou must run this command to interact with it."), ephemeral=True)
                return
            await interaction.response.defer()
            await msg.delete()

        button_send = Button(label="Send Embed", emoji=E.VERIFIED, style=discord.ButtonStyle.success)
        button_send.callback = send_callback

        button_delete = Button(label="Cancel Setup", emoji=E.ERROR, style=discord.ButtonStyle.danger)
        button_delete.callback = delete_callback

        msg = await ctx.send(view=V2.with_content(build_layout(), msgx))
        ctx.message = msg
