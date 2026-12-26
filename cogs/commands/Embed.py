import os
import asyncio
import re
import discord
from discord import ui
from discord.ext import commands
from discord.ui import Select, Button
from utils.Tools import *
from utils.emojis import E
from core.v2 import V2

URL = re.compile(r"https?://[^\s/.]+(\.[^\s/.]+)+(/\S*)?", re.I)


def image_url(text):
    text = text.strip()
    if not URL.fullmatch(text) or len(text) > 2048:
        raise ValueError("Invalid URL format")
    return text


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
            "color": None,
            "thumbnail": None,
            "image": None,
            "footer": None,
            "footer_icon": None,
            "author": None,
            "author_icon": None,
        }
        interaction_user = ctx.author

        def chk(m):
            return m.channel.id == ctx.channel.id and m.author.id == ctx.author.id and not m.author.bot

        def small_text(text, icon):
            text = ui.TextDisplay(f"-# {text}")
            return ui.Section(text, accessory=ui.Thumbnail(icon)) if icon else text

        def build_layout(controls: bool = True):
            # A plain ui.Container: V2.card never shows a colour, but here the user picks one.
            container = ui.Container(accent_color=state["color"])
            separator = lambda: ui.Separator(spacing=discord.SeparatorSpacing.small)

            if state["author"]:
                container.add_item(small_text(state["author"], state["author_icon"]))
            header = "\n".join(filter(None, [state["title"] and f"## {state['title']}", state["description"]]))
            if header:
                header = ui.TextDisplay(header)
                container.add_item(ui.Section(header, accessory=ui.Thumbnail(state["thumbnail"])) if state["thumbnail"] else header)
            elif state["thumbnail"]:
                container.add_item(ui.MediaGallery(discord.MediaGalleryItem(state["thumbnail"])))
            if state["fields"]:
                if container.children:
                    container.add_item(separator())
                container.add_item(ui.TextDisplay("\n\n".join(f"**{name}**\n{value}" for name, value in state["fields"])))
            if state["image"]:
                if container.children:
                    container.add_item(separator())
                container.add_item(ui.MediaGallery(discord.MediaGalleryItem(state["image"])))
            if state["footer"]:
                if container.children:
                    container.add_item(separator())
                container.add_item(small_text(state["footer"], state["footer_icon"]))
            if controls:
                container.add_item(ui.ActionRow(select))
                container.add_item(ui.ActionRow(button_send, button_delete))
            layout = ui.LayoutView(timeout=180)
            layout.add_item(container)
            return V2._fit(layout)

        async def update(**changes):
            """Apply the changes; undo them when Discord refuses the result."""
            before = dict(state)
            state.update(changes)
            try:
                await msg.edit(content=None, view=V2.with_content(build_layout(), msgx))
            except discord.HTTPException:
                state.update(before)
                await ctx.send(view=V2.simple("Discord did not accept that value, so nothing was changed. Please try another one."))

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
                    await update(title=tit.content)
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Description":
                await ctx.send(view=V2.simple("Please enter the **Description of the embed**:"))
                try:
                    desc = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    await update(description=desc.content)
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Color":
                await ctx.send(view=V2.simple("Please enter the color of the embed as a hexadecimal value (e.g., #FF0000 for red):"))
                try:
                    col = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    color = int(col.content.strip().lstrip("#"), 16)
                    if not 0 <= color <= 0xFFFFFF:
                        raise ValueError("Color out of range")
                    await update(color=color)
                except ValueError:
                    await ctx.send(view=V2.simple("Invalid color format. Please retry with a valid hexadecimal color value."))
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Thumbnail":
                await ctx.send(view=V2.simple("Please enter the **URL of the thumbnail:**"))
                try:
                    thumb = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    await update(thumbnail=image_url(thumb.content))
                except ValueError as e:
                    await ctx.send(str(e))
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Image":
                await ctx.send(view=V2.simple("Please enter the **URL of the image:**"))
                try:
                    img = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    await update(image=image_url(img.content))
                except ValueError as e:
                    await ctx.send(str(e))
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Footer Text":
                await ctx.send(view=V2.simple("Please enter the **text of the footer:**"))
                try:
                    foot = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    await update(footer=foot.content)
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Footer Icon":
                await ctx.send(view=V2.simple("Please enter the **URL of the footer icon:**"))
                try:
                    foot_icon = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    await update(footer_icon=image_url(foot_icon.content))
                    if not state["footer"]:
                        await ctx.send(view=V2.simple("The icon is saved. It appears once you set the **Footer Text**."))
                except ValueError as e:
                    await ctx.send(str(e))
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Author Text":
                await ctx.send(view=V2.simple("Please enter the **author text:**"))
                try:
                    auth_text = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    await update(author=auth_text.content)
                except asyncio.TimeoutError:
                    await ctx.send(view=V2.simple("Timed Out"))
            elif value == "Author Icon":
                await ctx.send(view=V2.simple("Please enter the **URL of the author icon:**"))
                try:
                    auth_icon = await ctx.bot.wait_for("message", timeout=30, check=chk)
                    await update(author_icon=image_url(auth_icon.content))
                    if not state["author"]:
                        await ctx.send(view=V2.simple("The icon is saved. It appears once you set the **Author Text**."))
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
                    await update(fields=state["fields"] + [(name.content, field_value.content)])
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
                if not tit.channel_mentions:
                    await ctx.send(view=V2.simple("You did not mention a channel. Press **Send Embed** and try again."))
                    return
                chnl = tit.channel_mentions[0]
                perms = chnl.permissions_for(ctx.author)
                can_send = perms.send_messages_in_threads if isinstance(chnl, discord.Thread) else perms.send_messages
                if not (perms.view_channel and can_send):
                    await ctx.send(view=V2.simple(f"You are not allowed to send messages in {chnl.mention}."))
                    return
                # Post the finished container without the builder controls.
                layout = build_layout(controls=False)
                if not layout.children[0].children:
                    await ctx.send(view=V2.simple("The embed is empty. Add a title or a description first."))
                    return
                try:
                    await chnl.send(view=layout)
                except discord.HTTPException:
                    await ctx.send(view=V2.simple(f"I couldn't send the embed in {chnl.mention}. Check my permissions there and the embed's content."))
                    return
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
