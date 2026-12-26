import asyncio
import discord
import aiosqlite
import json
from discord import ui
from discord.ext import commands
from utils.Tools import *
from utils.emojis import E
from core.v2 import V2

DB_PATH = "db/stickymessages.db"

_db_lock = asyncio.Lock()
_stickies = None  # {(guild_id, channel_id): row}, shared with cogs/events/stickymessage.py

async def setup_sticky_db():
    """Create or upgrade the table. Safe to run at every start."""
    async with _db_lock, aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """CREATE TABLE IF NOT EXISTS sticky_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                channel_id INTEGER,
                message_type TEXT,
                message_content TEXT,
                embed_data TEXT,
                enabled INTEGER DEFAULT 1,
                last_message_id INTEGER,
                delay_seconds INTEGER DEFAULT 0,
                trigger_count INTEGER DEFAULT 0,
                ignore_bots INTEGER DEFAULT 1,
                ignore_commands INTEGER DEFAULT 1,
                auto_delete_after INTEGER DEFAULT 0
            )"""
        )
        cursor = await db.execute("PRAGMA table_info(sticky_messages)")
        existing = {row[1] for row in await cursor.fetchall()}
        for column, default in (("delay_seconds", 0), ("trigger_count", 0), ("ignore_bots", 1), ("ignore_commands", 1), ("auto_delete_after", 0)):
            if column not in existing:
                await db.execute(f"ALTER TABLE sticky_messages ADD COLUMN {column} INTEGER DEFAULT {default}")
        await db.commit()

        # Older versions added a row per edit: keep the newest, with the last posted message id.
        try:
            await db.execute("BEGIN IMMEDIATE")
            await db.execute(
                """UPDATE sticky_messages SET last_message_id = (
                    SELECT MAX(other.last_message_id) FROM sticky_messages other
                    WHERE other.guild_id = sticky_messages.guild_id AND other.channel_id = sticky_messages.channel_id
                ) WHERE last_message_id IS NULL"""
            )
            await db.execute(
                "DELETE FROM sticky_messages WHERE id NOT IN (SELECT MAX(id) FROM sticky_messages GROUP BY guild_id, channel_id)"
            )
            await db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_sticky_channel ON sticky_messages (guild_id, channel_id)")
            await db.commit()
        except Exception:
            await db.rollback()
            raise

async def get_sticky(guild_id, channel_id):
    """The channel's sticky row or None. Cached: it is read for every message."""
    global _stickies
    if _stickies is None:
        async with _db_lock:
            if _stickies is None:
                async with aiosqlite.connect(DB_PATH) as db:
                    db.row_factory = aiosqlite.Row
                    cursor = await db.execute("SELECT * FROM sticky_messages")
                    _stickies = {(row["guild_id"], row["channel_id"]): dict(row) for row in await cursor.fetchall()}
                return _stickies.get((guild_id, channel_id))
    return _stickies.get((guild_id, channel_id))

async def write_sticky(sql, params):
    """Run one write and drop the cache, so the listener sees the change at once."""
    global _stickies
    async with _db_lock, aiosqlite.connect(DB_PATH) as db:
        await db.execute(sql, params)
        await db.commit()
        _stickies = None

async def set_last_message(guild_id, channel_id, message_id):
    """Remember the newest post. Returns False if the sticky is gone."""
    async with _db_lock, aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "UPDATE sticky_messages SET last_message_id = ? WHERE guild_id = ? AND channel_id = ?",
            (message_id, guild_id, channel_id)
        )
        await db.commit()
        if _stickies is not None and (guild_id, channel_id) in _stickies:
            _stickies[(guild_id, channel_id)]["last_message_id"] = message_id
        return cursor.rowcount > 0

async def delete_sticky(guild_id, channel_id):
    """Delete the row and return it as (last_message_id,), or None if there was none."""
    global _stickies
    async with _db_lock, aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT last_message_id FROM sticky_messages WHERE guild_id = ? AND channel_id = ?", (guild_id, channel_id))
        row = await cursor.fetchone()
        await db.execute("DELETE FROM sticky_messages WHERE guild_id = ? AND channel_id = ?", (guild_id, channel_id))
        await db.commit()
        _stickies = None
        return row

async def save_sticky(guild_id, channel_id, message_type, message_content, embed_data):
    # Upsert keeps last_message_id, so the listener can still remove the old post.
    await write_sticky(
        """INSERT INTO sticky_messages (guild_id, channel_id, message_type, message_content, embed_data, enabled)
        VALUES (?, ?, ?, ?, ?, 1)
        ON CONFLICT (guild_id, channel_id) DO UPDATE SET message_type = excluded.message_type,
        message_content = excluded.message_content, embed_data = excluded.embed_data, enabled = 1""",
        (guild_id, channel_id, message_type, message_content, embed_data)
    )

class StickySetupView(ui.LayoutView):
    def __init__(self, ctx, sticky_cog):
        super().__init__(timeout=300.0)
        self.ctx = ctx
        self.sticky_cog = sticky_cog
        self.container = ui.Container(accent_color=None)

        self.setup_content()
        self.add_item(self.container)

    def setup_content(self):
        self.container.clear_items()

        self.container.add_item(ui.TextDisplay("# Sticky Setup"))
        self.container.add_item(ui.Separator())

        self.container.add_item(
            ui.TextDisplay(
                "Choose the type of sticky message you want to create:\n\n"
                "**Container:** Create a sticky message with title, content, and optional thumbnail.\n"
                "**Text:** Create a simple text-based sticky message."
            )
        )

        self.container.add_item(ui.Separator())

        button_row = ui.ActionRow(
            ui.Button(
                label="Container",
                style=discord.ButtonStyle.primary,
                custom_id="container_button"
            ),
            ui.Button(
                label="Text",
                style=discord.ButtonStyle.secondary,
                custom_id="text_button"
            )
        )
        button_row.children[0].callback = self.container_button_callback
        button_row.children[1].callback = self.text_button_callback
        self.container.add_item(button_row)

    async def container_button_callback(self, interaction: discord.Interaction):
        if interaction.user != self.ctx.author:
            await interaction.response.send_message(view=V2.simple("You cannot interact with this menu."), ephemeral=True)
            return

        modal = ContainerModal(self.ctx, self.sticky_cog)
        await interaction.response.send_modal(modal)

    async def text_button_callback(self, interaction: discord.Interaction):
        if interaction.user != self.ctx.author:
            await interaction.response.send_message(view=V2.simple("You cannot interact with this menu."), ephemeral=True)
            return

        modal = TextModal(self.ctx, self.sticky_cog)
        await interaction.response.send_modal(modal)

    async def on_timeout(self):
        try:
            self.container.clear_items()
            self.container.add_item(ui.TextDisplay("# Setup Timeout"))
            self.container.add_item(ui.Separator())
            self.container.add_item(ui.TextDisplay("Setup session expired after 5 minutes of no interaction."))
        except:
            pass

class ContainerModal(ui.Modal, title="Container Sticky Setup"):
    def __init__(self, ctx, sticky_cog):
        super().__init__()
        self.ctx = ctx
        self.sticky_cog = sticky_cog

        self.title_input = ui.TextInput(
            label="Title",
            placeholder="Enter the title for your sticky message",
            required=True,
            max_length=100
        )
        self.add_item(self.title_input)

        self.content_input = ui.TextInput(
            label="Content",
            placeholder="Enter the main content",
            style=discord.TextStyle.paragraph,
            required=True,
            max_length=2000
        )
        self.add_item(self.content_input)

        self.thumbnail_input = ui.TextInput(
            label="Thumbnail Link (Optional)",
            placeholder="Enter image URL for thumbnail (optional)",
            required=False,
            max_length=500
        )
        self.add_item(self.thumbnail_input)

    async def on_submit(self, interaction: discord.Interaction):
        embed_data = {
            "title": self.title_input.value,
            "content": self.content_input.value
        }

        if self.thumbnail_input.value:
            embed_data["thumbnail"] = self.thumbnail_input.value

        await save_sticky(self.ctx.guild.id, self.ctx.channel.id, 'container', None, json.dumps(embed_data))

        success_container = ui.Container(accent_color=None)
        success_container.add_item(ui.TextDisplay(f"# {E.VERIFIED} Sticky Setup Complete"))
        success_container.add_item(ui.Separator())

        success_text = (
            f"**Title:** {self.title_input.value}\n"
            f"**Content:** {self.content_input.value[:150]}{'...' if len(self.content_input.value) > 150 else ''}\n"
        )
        if self.thumbnail_input.value:
            success_text += f"**Thumbnail:** {self.thumbnail_input.value}\n"
        success_text += f"\nSticky message has been set up in {self.ctx.channel.mention}"

        success_container.add_item(ui.TextDisplay(success_text))

        success_view = ui.LayoutView()
        success_view.add_item(success_container)

        await interaction.response.edit_message(view=success_view)

class TextModal(ui.Modal, title="Text Sticky Setup"):
    def __init__(self, ctx, sticky_cog):
        super().__init__()
        self.ctx = ctx
        self.sticky_cog = sticky_cog

        self.content_input = ui.TextInput(
            label="Content",
            placeholder="Enter your sticky message content",
            style=discord.TextStyle.paragraph,
            required=True,
            max_length=2000
        )
        self.add_item(self.content_input)

    async def on_submit(self, interaction: discord.Interaction):
        await save_sticky(self.ctx.guild.id, self.ctx.channel.id, 'text', self.content_input.value, None)

        success_container = ui.Container(accent_color=None)
        success_container.add_item(ui.TextDisplay(f"# {E.VERIFIED} Sticky Setup Complete"))
        success_container.add_item(ui.Separator())
        success_container.add_item(
            ui.TextDisplay(
                f"**Content:** {self.content_input.value[:200]}{'...' if len(self.content_input.value) > 200 else ''}\n\n"
                f"Sticky message has been set up in {self.ctx.channel.mention}"
            )
        )

        success_view = ui.LayoutView()
        success_view.add_item(success_container)

        await interaction.response.edit_message(view=success_view)

class StickyListView(ui.LayoutView):
    def __init__(self, ctx, sticky_messages, start=1):
        super().__init__(timeout=300.0)
        self.ctx = ctx
        self.start = start
        self.sticky_messages = sticky_messages
        self.container = ui.Container(accent_color=None)

        self.setup_content()
        self.add_item(self.container)

    def setup_content(self):
        self.container.clear_items()

        self.container.add_item(ui.TextDisplay("# Sticky Messages List"))
        self.container.add_item(ui.Separator())

        if not self.sticky_messages:
            self.container.add_item(ui.TextDisplay("No sticky messages found in this server."))
        else:
            for idx, sticky in enumerate(self.sticky_messages, self.start):
                channel = self.ctx.guild.get_channel(sticky['channel_id'])
                channel_mention = channel.mention if channel else f"Unknown Channel ({sticky['channel_id']})"
                status = f"{E.ENABLED} Enabled" if sticky['enabled'] else f"{E.DISABLED} Disabled"

                sticky_info = (
                    f"**{idx}. {channel_mention}**\n"
                    f"Type: `{sticky['message_type']}`\n"
                    f"Status: {status}\n"
                )

                if sticky['message_type'] == 'text':
                    content_preview = sticky['message_content'][:50] + "..." if sticky['message_content'] and len(sticky['message_content']) > 50 else sticky['message_content']
                    sticky_info += f"Preview: {content_preview}\n"
                elif sticky['message_type'] == 'container' and sticky['embed_data']:
                    try:
                        data = json.loads(sticky['embed_data'])
                        sticky_info += f"Title: {data.get('title', 'N/A')}\n"
                    except:
                        pass

                self.container.add_item(ui.TextDisplay(sticky_info))
                if idx < self.start + len(self.sticky_messages) - 1:
                    self.container.add_item(ui.Separator())

class StickyConfigView(ui.LayoutView):
    def __init__(self, ctx, sticky_data):
        super().__init__(timeout=300.0)
        self.ctx = ctx
        self.sticky_data = sticky_data
        self.container = ui.Container(accent_color=None)

        self.setup_content()
        self.add_item(self.container)

    def setup_content(self):
        self.container.clear_items()

        self.container.add_item(ui.TextDisplay("# Sticky Message Configuration"))
        self.container.add_item(ui.Separator())

        if not self.sticky_data:
            self.container.add_item(ui.TextDisplay("No sticky message found in this channel."))
        else:
            status = f"{E.ENABLED} Enabled" if self.sticky_data['enabled'] else f"{E.DISABLED} Disabled"

            config_text = (
                f"**Channel:** {self.ctx.channel.mention}\n"
                f"**Type:** `{self.sticky_data['message_type']}`\n"
                f"**Status:** {status}\n"
                f"**Delay:** {self.sticky_data['delay_seconds']} seconds\n"
                f"**Trigger Count:** {self.sticky_data['trigger_count']} messages\n"
                f"**Ignore Bots:** {'Yes' if self.sticky_data['ignore_bots'] else 'No'}\n"
                f"**Ignore Commands:** {'Yes' if self.sticky_data['ignore_commands'] else 'No'}\n"
                f"**Auto Delete:** {self.sticky_data['auto_delete_after']} seconds (0 = disabled)\n"
            )

            self.container.add_item(ui.TextDisplay(config_text))

            if self.sticky_data['message_type'] == 'text' and self.sticky_data['message_content']:
                self.container.add_item(ui.Separator())
                self.container.add_item(ui.TextDisplay(f"**Content:**\n{self.sticky_data['message_content']}"))
            elif self.sticky_data['message_type'] == 'container' and self.sticky_data['embed_data']:
                try:
                    data = json.loads(self.sticky_data['embed_data'])
                    self.container.add_item(ui.Separator())
                    content_text = (
                        f"**Title:** {data.get('title', 'N/A')}\n"
                        f"**Content:** {data.get('content', 'N/A')}"
                    )
                    if data.get('thumbnail'):
                        content_text += f"\n**Thumbnail:** {data.get('thumbnail')}"
                    self.container.add_item(ui.TextDisplay(content_text))
                except:
                    pass

class Sticky(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        # Awaited before the cog is added, so no command can run against the old table.
        await setup_sticky_db()

    async def send_not_found(self, ctx, text):
        container = ui.Container(accent_color=None)
        container.add_item(ui.TextDisplay(f"# {E.ERROR} No Sticky Found"))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(text))
        view = ui.LayoutView()
        view.add_item(container)
        await ctx.reply(view=view)

    @commands.group(name="sticky", invoke_without_command=True)
    @commands.has_permissions(manage_channels=True)
    @blacklist_check()
    @ignore_check()
    async def sticky(self, ctx):
        await ctx.send_help(ctx.command)

    @sticky.command(name="setup")
    @commands.has_permissions(manage_channels=True)
    @blacklist_check()
    @ignore_check()
    async def sticky_setup(self, ctx):
        view = StickySetupView(ctx, self)
        await ctx.reply(view=view)

    @sticky.command(name="remove")
    @commands.has_permissions(manage_channels=True)
    @blacklist_check()
    @ignore_check()
    async def sticky_remove(self, ctx):
        # The row goes first: the listener then drops anything it is posting right now.
        sticky = await delete_sticky(ctx.guild.id, ctx.channel.id)

        if not sticky:
            await self.send_not_found(ctx, "There is no sticky message set up in this channel.")
            return

        if sticky[0]:
            try:
                await ctx.channel.get_partial_message(sticky[0]).delete()
            except discord.HTTPException:
                pass

        await ctx.message.add_reaction(E.VERIFIED)

    @sticky.command(name="list")
    @commands.has_permissions(manage_channels=True)
    @blacklist_check()
    @ignore_check()
    async def sticky_list(self, ctx):
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM sticky_messages WHERE guild_id = ?",
                (ctx.guild.id,)
            )
            rows = await cursor.fetchall()
            sticky_messages = [dict(row) for row in rows]

        # A message holds 40 components at most, so long lists are split.
        for start in range(0, max(len(sticky_messages), 1), 15):
            await ctx.reply(view=StickyListView(ctx, sticky_messages[start:start + 15], start + 1))

    @sticky.command(name="toggle")
    @commands.has_permissions(manage_channels=True)
    @blacklist_check()
    @ignore_check()
    async def sticky_toggle(self, ctx):
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "SELECT enabled FROM sticky_messages WHERE guild_id = ? AND channel_id = ?",
                (ctx.guild.id, ctx.channel.id)
            )
            row = await cursor.fetchone()

        if not row:
            await self.send_not_found(ctx, "There is no sticky message set up in this channel.")
            return

        new_state = 0 if row[0] else 1
        await write_sticky(
            "UPDATE sticky_messages SET enabled = ? WHERE guild_id = ? AND channel_id = ?",
            (new_state, ctx.guild.id, ctx.channel.id)
        )

        status = "enabled" if new_state else "disabled"
        emoji = E.ENABLED if new_state else E.DISABLED

        success_container = ui.Container(accent_color=None)
        success_container.add_item(ui.TextDisplay(f"# {emoji} Sticky {status.title()}"))
        success_container.add_item(ui.Separator())
        success_container.add_item(ui.TextDisplay(f"Sticky message has been {status} in {ctx.channel.mention}"))

        success_view = ui.LayoutView()
        success_view.add_item(success_container)

        await ctx.reply(view=success_view)

    @sticky.command(name="edit")
    @commands.has_permissions(manage_channels=True)
    @blacklist_check()
    @ignore_check()
    async def sticky_edit(self, ctx):
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM sticky_messages WHERE guild_id = ? AND channel_id = ?",
                (ctx.guild.id, ctx.channel.id)
            )
            row = await cursor.fetchone()

            if not row:
                error_container = ui.Container(accent_color=None)
                error_container.add_item(ui.TextDisplay(f"# {E.ERROR} No Sticky Found"))
                error_container.add_item(ui.Separator())
                error_container.add_item(ui.TextDisplay("There is no sticky message set up in this channel to edit."))

                error_view = ui.LayoutView()
                error_view.add_item(error_container)

                await ctx.reply(view=error_view)
                return

            sticky_data = dict(row)

        view = StickySetupView(ctx, self)

        info_container = ui.Container(accent_color=None)
        info_container.add_item(ui.TextDisplay("# ✏️ Edit Sticky Message"))
        info_container.add_item(ui.Separator())
        info_container.add_item(
            ui.TextDisplay(
                "Click a button below to edit your sticky message.\n"
                "The new content will replace the existing one."
            )
        )

        info_view = ui.LayoutView()
        info_view.add_item(info_container)

        await ctx.reply(view=view)

    @sticky.command(name="config")
    @commands.has_permissions(manage_channels=True)
    @blacklist_check()
    @ignore_check()
    async def sticky_config(self, ctx):
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM sticky_messages WHERE guild_id = ? AND channel_id = ?",
                (ctx.guild.id, ctx.channel.id)
            )
            row = await cursor.fetchone()
            sticky_data = dict(row) if row else None

        view = StickyConfigView(ctx, sticky_data)
        await ctx.reply(view=view)

async def setup(bot):
    await bot.add_cog(Sticky(bot))
