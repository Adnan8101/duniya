from __future__ import annotations
import discord
from discord.ext import commands
from discord import app_commands, Interaction
from core import Cog, Bot
from utils.Tools import getConfig
from cogs.commands.help import HelpLayout
from core.v2 import V2

class HelpSlash(Cog, name="helpslash"):
    def __init__(self, client: Bot):
        self.bot = client

    @app_commands.command(name="help", description="Shows help about the bot and commands")
    async def help_slash(self, interaction: Interaction):
        try:
            if interaction.guild:
                data = await getConfig(interaction.guild.id)
                prefix = data["prefix"]
            else:
                prefix = "/"
            await interaction.response.defer()

            class FakeContext:
                def __init__(self, inter):
                    self.author = inter.user
                    self.guild = inter.guild
                    self.bot = inter.client
                    self.me = inter.guild.me if inter.guild else inter.client.user
                    self.prefix = "/"
                    self.interaction = inter

            fake_ctx = FakeContext(interaction)
            view = HelpLayout(help_cog=self, ctx=fake_ctx, server_prefix=prefix)
            await interaction.edit_original_response(view=view)
        except Exception as e:
            if not interaction.response.is_done():
                await interaction.response.send_message(view=V2.simple(f"An error occurred: {e}"), ephemeral=True)
            else:
                await interaction.followup.send(view=V2.simple(f"An error occurred: {e}"), ephemeral=True)

async def setup(client):
    await client.add_cog(HelpSlash(client))
