import json
import sys
import os
import discord
from discord.ext import commands
from core import Context
import aiosqlite
from utils.config import OWNER_IDS, PREFIX
from db.adminlock_db import adminlock_db
from utils.emojis import E
from core.v2 import V2

async def setup_db():
    os.makedirs("db", exist_ok=True)
    async with aiosqlite.connect("db/prefix.db") as db:
        await db.execute("CREATE TABLE IF NOT EXISTS prefixes (guild_id INTEGER PRIMARY KEY, prefix TEXT NOT NULL)")
        await db.commit()

def read_json(file_path):
    try:
        with open(file_path, "r") as file:
            return json.load(file)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"guilds": {}}

def write_json(file_path, data):
    with open(file_path, "w") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)

def get_or_create_guild_config(file_path, guild_id, default_config):
    data = read_json(file_path)
    if "guilds" not in data:
        data["guilds"] = {}
    guild_id_str = str(guild_id)
    if guild_id_str not in data["guilds"]:
        data["guilds"][guild_id_str] = default_config
        write_json(file_path, data)
    return data["guilds"][guild_id_str]

def update_guild_config(file_path, guild_id, new_data):
    data = read_json(file_path)
    if "guilds" not in data:
        data["guilds"] = {}
    data["guilds"][str(guild_id)] = new_data
    write_json(file_path, data)

def getIgnore(guild_id):
    default_config = {"channel": [], "role": None, "user": [], "bypassrole": None, "bypassuser": [], "commands": []}
    return get_or_create_guild_config("ignore.json", guild_id, default_config)

def updateignore(guild_id, data):
    update_guild_config("ignore.json", guild_id, data)

_prefix_cache = {}
_np_users = None
_np_version = 0  # bumped on every write, so a load that was already running is not cached

async def getConfig(guildID):
    if guildID in _prefix_cache:
        return {"prefix": _prefix_cache[guildID]}
    async with aiosqlite.connect("db/prefix.db") as db:
        await db.execute("CREATE TABLE IF NOT EXISTS prefixes (guild_id INTEGER PRIMARY KEY, prefix TEXT NOT NULL)")
        async with db.execute("SELECT prefix FROM prefixes WHERE guild_id = ?", (guildID,)) as cursor:
            row = await cursor.fetchone()
            if row:
                _prefix_cache[guildID] = row[0]
                return {"prefix": row[0]}
            defaultConfig = {"prefix": PREFIX}
            await updateConfig(guildID, defaultConfig)
            return defaultConfig

async def updateConfig(guildID, data):
    async with aiosqlite.connect("db/prefix.db") as db:
        await db.execute("CREATE TABLE IF NOT EXISTS prefixes (guild_id INTEGER PRIMARY KEY, prefix TEXT NOT NULL)")
        await db.execute("INSERT OR REPLACE INTO prefixes (guild_id, prefix) VALUES (?, ?)", (guildID, data["prefix"]))
        await db.commit()
    _prefix_cache[guildID] = data["prefix"]

async def get_np_users() -> set:
    """User ids with no-prefix access. Cached: it is read for every message."""
    global _np_users
    users = _np_users
    if users is None:
        version = _np_version
        async with aiosqlite.connect("db/np.db") as db:
            await db.execute("CREATE TABLE IF NOT EXISTS np (id INTEGER PRIMARY KEY, expiry_time TEXT NULL)")
            async with db.execute("SELECT id FROM np") as cursor:
                users = {row[0] for row in await cursor.fetchall()}
        if version == _np_version:
            _np_users = users
    return users

def invalidate_np_users():
    """Call after every write to the np table."""
    global _np_users, _np_version
    _np_version += 1
    _np_users = None

def restart_program():
    python = sys.executable
    os.execl(python, python, *sys.argv)

def blacklist_check():
    async def predicate(ctx):
        async with aiosqlite.connect("db/block.db") as db:
            cursor = await db.execute("SELECT 1 FROM user_blacklist WHERE user_id = ?", (str(ctx.author.id),))
            if await cursor.fetchone():
                return False
            if ctx.guild:
                cursor = await db.execute("SELECT 1 FROM guild_blacklist WHERE guild_id = ?", (str(ctx.guild.id),))
                if await cursor.fetchone():
                    return False
        return True
    return commands.check(predicate)

async def get_ignore_data(guild_id: int) -> dict:
    async with aiosqlite.connect("db/ignore.db") as db:
        data = {"channel": set(), "user": set(), "command": set(), "bypassuser": set()}
        async with db.execute("SELECT channel_id FROM ignored_channels WHERE guild_id = ?", (guild_id,)) as cursor:
            data["channel"] = {str(r[0]) for r in await cursor.fetchall()}
        async with db.execute("SELECT user_id FROM ignored_users WHERE guild_id = ?", (guild_id,)) as cursor:
            data["user"] = {str(r[0]) for r in await cursor.fetchall()}
        async with db.execute("SELECT command_name FROM ignored_commands WHERE guild_id = ?", (guild_id,)) as cursor:
            data["command"] = {r[0].strip().lower() for r in await cursor.fetchall()}
        async with db.execute("SELECT user_id FROM bypassed_users WHERE guild_id = ?", (guild_id,)) as cursor:
            data["bypassuser"] = {str(r[0]) for r in await cursor.fetchall()}
    return data

def ignore_check():
    async def predicate(ctx):
        if not ctx.guild:
            return True
        try:
            data = await get_ignore_data(ctx.guild.id)
        except Exception:
            return True
        if str(ctx.author.id) in data["bypassuser"] or ctx.author.id in OWNER_IDS:
            return True
        if str(ctx.channel.id) in data["channel"] or str(ctx.author.id) in data["user"]:
            return False
        if ctx.command and data["command"]:
            # Resolve the stored names, so an alias or a full subcommand path matches
            # the right command, and ignoring a group also covers its subcommands.
            ignored = {ctx.bot.get_command(name) for name in data["command"]}
            if ctx.command in ignored or any(parent in ignored for parent in ctx.command.parents):
                return False
        return True
    return commands.check(predicate)

def adminlock_check():
    async def predicate(ctx: Context):
        if ctx.author.id in OWNER_IDS:
            return True
        if await adminlock_db.is_locked():
            from discord import ui
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay("The bot is currently under maintenance. Please try again later"))
            view = ui.LayoutView()
            view.add_item(container)
            await ctx.send(view=view)
            return False
        return True
    return commands.check(predicate)

async def is_topcheck_enabled(guild_id: int):
    async with aiosqlite.connect("db/topcheck.db") as db:
        async with db.execute("SELECT enabled FROM topcheck WHERE guild_id = ?", (guild_id,)) as cursor:
            row = await cursor.fetchone()
            return row is not None and row[0] == 1


def top_check():
    async def predicate(ctx):
        if not ctx.guild:
            return True
        if ctx.author == ctx.guild.owner or ctx.author.id in OWNER_IDS:
            return True
        if await is_topcheck_enabled(ctx.guild.id):
            if ctx.author.top_role <= ctx.guild.me.top_role:
                embed = discord.Embed(
                    title=f"{E.ERROR} Access Denied",
                    description="Your top role must be **higher** than my top role to use this command.",
                    color=0x000000,
                )
                await ctx.send(view=V2.embed_to_v2(embed))
                return False
        return True
    return commands.check(predicate)
