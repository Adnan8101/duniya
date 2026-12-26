import asyncio
import discord
import json
from discord import ui
from discord.ext import commands
from cogs.commands.sticky import get_sticky, set_last_message
from utils.logger import logger

REPOST_INTERVAL = 2  # seconds between two reposts in a busy channel

class StickyMessageListener(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.active = set()   # channels being reposted right now
        self.pending = set()  # channels that got another message meanwhile

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot:
            return

        if not message.guild:
            return

        sticky = await get_sticky(message.guild.id, message.channel.id)
        if not sticky or not sticky['enabled']:
            return

        # One repost at a time per channel; a burst of messages shares the next one.
        channel_id = message.channel.id
        if channel_id in self.active:
            self.pending.add(channel_id)
            return

        self.active.add(channel_id)
        try:
            while True:
                self.pending.discard(channel_id)
                await self.repost(message.guild.id, message.channel)
                await asyncio.sleep(REPOST_INTERVAL)
                if channel_id not in self.pending:
                    break
        finally:
            self.active.discard(channel_id)
            self.pending.discard(channel_id)

    async def repost(self, guild_id, channel):
        sticky_dict = await get_sticky(guild_id, channel.id)
        if not sticky_dict or not sticky_dict['enabled']:
            return

        if sticky_dict['last_message_id']:
            try:
                await channel.get_partial_message(sticky_dict['last_message_id']).delete()
            except discord.HTTPException:
                pass

        new_sticky_message = None

        try:
            if sticky_dict['message_type'] == 'text' and sticky_dict['message_content']:
                new_sticky_message = await channel.send(sticky_dict['message_content'])

            elif sticky_dict['message_type'] == 'container' and sticky_dict['embed_data']:
                data = json.loads(sticky_dict['embed_data'])

                container = ui.Container(accent_color=None)
                container.add_item(ui.TextDisplay(f"# {data.get('title', 'Sticky Message')}"))
                container.add_item(ui.Separator())

                if data.get('thumbnail'):
                    container.add_item(
                        ui.Section(
                            ui.TextDisplay(data.get('content', '')),
                            accessory=ui.Thumbnail(data['thumbnail'])
                        )
                    )
                else:
                    container.add_item(ui.TextDisplay(data.get('content', '')))

                view = ui.LayoutView()
                view.add_item(container)

                new_sticky_message = await channel.send(view=view)
        except Exception as e:
            logger.error("STICKY", f"Error sending sticky in channel {channel.id}: {e}")

        if new_sticky_message:
            saved = await set_last_message(guild_id, channel.id, new_sticky_message.id)
            if not saved:  # removed while this one was being posted
                try:
                    await new_sticky_message.delete()
                except discord.HTTPException:
                    pass

async def setup(bot):
    await bot.add_cog(StickyMessageListener(bot))
