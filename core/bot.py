from __future__ import annotations
from discord.ext import commands
import discord
import aiohttp
import asyncio
import typing
from typing import List
import aiosqlite
from utils.config import OWNER_IDS, PREFIX
from utils import getConfig, updateConfig, setup_db
from .Context import Context
from colorama import Fore, Style, init
from utils.Tools import getIgnore
from db.adminlock_db import adminlock_db
from utils.modrole import modrole

init(autoreset=True)

extensions: List[str] = ["cogs"]

class Bot(commands.AutoShardedBot):
    def __init__(self, *args, **kwargs):
        intents = discord.Intents.all()
        intents.presences = True
        intents.members = True
        super().__init__(
            command_prefix=self.get_prefix,
            case_insensitive=True,
            intents=intents,
            status=discord.Status.online,
            strip_after_prefix=True,
            owner_ids=set(OWNER_IDS),
            # Never ping roles/everyone by default. Role mentions in Components V2
            # containers still render as @Role, they just no longer notify members.
            # Commands that intentionally need a ping must pass
            # allowed_mentions=discord.AllowedMentions(roles=True, ...) explicitly.
            allowed_mentions=discord.AllowedMentions(everyone=False, replied_user=False, roles=False),
            sync_commands_debug=True,
            sync_commands=True,
            shard_count=2,
        )
        self.status_rotation_task = None
        self.current_status_index = 0
        self.add_check(self.global_adminlock_check)
        self.before_invoke(self._modrole_before_invoke)

    def add_command(self, command, /):
        super().add_command(command)
        # Centralised Modrole hook: wraps native user-permission checks so configured
        # Modroles can authorise the command (see utils/modrole.py).
        modrole.instrument(command)

    async def _modrole_before_invoke(self, ctx):
        # Consumes one action from the member's Modrole limit when the command was
        # authorised through a Modrole. Raises ModroleLimitReached if exhausted.
        await modrole.consume(ctx)

    async def global_adminlock_check(self, ctx):
        if ctx.author.id in OWNER_IDS:
            return True
        if await adminlock_db.is_locked():
            from discord import ui
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay("The bot is currently under maintenance. Please try again later"))
            view = ui.LayoutView()
            view.add_item(container)
            try:
                await ctx.send(view=view)
            except Exception:
                pass
            return False
        return True

    async def setup_hook(self):
        await setup_db()
        await adminlock_db.init_db()
        await self.load_extensions()
        self.status_rotation_task = asyncio.create_task(self.rotate_status())

    async def load_extensions(self):
        for extension in extensions:
            try:
                await self.load_extension(extension)
            except Exception as e:
                print(f"{Fore.RED}{Style.BRIGHT}Failed to load extension {extension}. {e}{Style.RESET_ALL}")

    async def rotate_status(self):
        await self.wait_until_ready()
        statuses = ["Watching Over Shared Servers", "Listening to /help", "Managing Your Server"]
        while not self.is_closed():
            try:
                current_status = statuses[self.current_status_index]
                activity = discord.Activity(type=discord.ActivityType.custom, name="Custom Status", state=current_status)
                await self.change_presence(status=discord.Status.online, activity=activity)
                self.current_status_index = (self.current_status_index + 1) % len(statuses)
                await asyncio.sleep(360)
            except Exception as e:
                print(f"{Fore.RED}Error rotating status: {e}{Style.RESET_ALL}")
                await asyncio.sleep(60)

    async def send_raw(self, channel_id: int, content: str, **kwargs) -> typing.Optional[discord.Message]:
        return await self.http.send_message(channel_id, content, **kwargs)

    async def invoke_help_command(self, ctx: Context) -> None:
        return await ctx.send_help(ctx.command)

    async def fetch_message_by_channel(self, channel: discord.TextChannel, messageID: int) -> typing.Optional[discord.Message]:
        async for msg in channel.history(limit=1, before=discord.Object(messageID + 1), after=discord.Object(messageID - 1)):
            return msg

    async def get_prefix(self, message: discord.Message):
        if message.guild:
            guild_id = message.guild.id
            async with aiosqlite.connect("db/np.db") as db:
                await db.execute("CREATE TABLE IF NOT EXISTS np (id INTEGER PRIMARY KEY, expiry_time TEXT NULL)")
                async with db.execute("SELECT id FROM np WHERE id = ?", (message.author.id,)) as cursor:
                    row = await cursor.fetchone()
                    data = await getConfig(guild_id)
                    prefix = data["prefix"]
                    if row:
                        return commands.when_mentioned_or(prefix, "")(self, message)
                    return commands.when_mentioned_or(prefix)(self, message)
        else:
            async with aiosqlite.connect("db/np.db") as db:
                await db.execute("CREATE TABLE IF NOT EXISTS np (id INTEGER PRIMARY KEY, expiry_time TEXT NULL)")
                async with db.execute("SELECT id FROM np WHERE id = ?", (message.author.id,)) as cursor:
                    row = await cursor.fetchone()
                    if row:
                        return commands.when_mentioned_or(PREFIX, "")(self, message)
                    return commands.when_mentioned_or(PREFIX)(self, message)

    async def on_message_edit(self, before, after):
        ctx: Context = await self.get_context(after, cls=Context)
        if before.content != after.content:
            if after.guild is None or after.author.bot:
                return
            if ctx.command is None:
                return
            if isinstance(ctx.channel, discord.Thread):
                return
            await self.invoke(ctx)

    def __repr__(self):
        return f"<Bot user={self.user!r} id={self.user.id if self.user else None}>"
