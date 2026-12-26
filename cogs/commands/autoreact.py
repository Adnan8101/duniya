import asyncio
import discord
from discord import ui
from discord .ext import commands
import aiosqlite
import re
from utils.emojis import E
from utils .Tools import *

DB_PATH ="db/autoreact.db"

# Custom emojis, flags, keycaps, and any other emoji with its skin tone and joined parts.
_BASE =(r"[\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u21aa\u231a-\u23ff\u24c2\u25aa-\u25fe\u2600-\u27bf"
r"\u2934\u2935\u2b05-\u2b55\u3030\u303d\u3297\u3299\U0001f000-\U0001f1e5\U0001f200-\U0001faff]"
r"\ufe0f?[\U0001f3fb-\U0001f3ff]?")
EMOJI_RE =re .compile (
r"<a?:\w+:\d+>|[\U0001f1e6-\U0001f1ff]{2}|[0-9#*]\ufe0f?\u20e3|"
+_BASE +r"(?:\u200d"+_BASE +r")*[\U000e0020-\U000e007f]*")

_db_lock =asyncio .Lock ()
_triggers =None  # {guild_id: [(trigger, emojis), ...]}, shared with cogs/events/autoreact.py

async def get_triggers (guild_id ):
    """The guild's triggers. Cached: they are read for every message."""
    global _triggers
    if _triggers is None :
        async with _db_lock ,aiosqlite .connect (DB_PATH )as db :
            cursor =await db .execute ("SELECT guild_id, trigger, emojis FROM autoreact")
            loaded ={}
            for row_guild ,trigger ,emojis in await cursor .fetchall ():
                loaded .setdefault (row_guild ,[]).append ((trigger ,emojis ))
            _triggers =loaded
            return loaded .get (guild_id ,[])
    return _triggers .get (guild_id ,[])

async def write_triggers (sql ,params ):
    global _triggers
    async with _db_lock ,aiosqlite .connect (DB_PATH )as db :
        await db .execute (sql ,params )
        await db .commit ()
        _triggers =None

class AutoReaction (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .bot .loop .create_task (self .setup_database ())

    async def setup_database (self ):
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ("""
                CREATE TABLE IF NOT EXISTS autoreact (
                    guild_id INTEGER,
                    trigger TEXT,
                    emojis TEXT,
                    PRIMARY KEY(guild_id, trigger)
                )
            """)
            await db .commit ()

    async def get_triggers (self ,guild_id ):
        return await get_triggers (guild_id )

    async def trigger_exists (self ,guild_id ,trigger ):
        # Older rows may hold capital letters.
        return next ((t for t ,_ in await get_triggers (guild_id )if t .lower ()==trigger ),None )

    async def send_message(self, ctx, title=None, description=None):
        view = ui.LayoutView(timeout=60.0)
        container = ui.Container(accent_color=None)

        if title:
            container.add_item(ui.TextDisplay(f"# {title}"))
            container.add_item(ui.Separator())

        if description:
            container.add_item(ui.TextDisplay(description))

        view.add_item(container)
        await ctx.reply(view=view, allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, replied_user=False))

    @commands .group (name ="react",aliases =["autoreact"],help ="Lists all subcommands of autoreact group.",invoke_without_command =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,4 ,commands .BucketType .user )
    @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
    @commands .guild_only ()
    @commands .has_permissions (administrator =True )
    async def react (self ,ctx ):
        if ctx .subcommand_passed is None :
            await ctx .send_help (ctx .command )
            ctx .command .reset_cooldown (ctx )

    @react .command (name ="add",aliases =["set","create"],help ="Adds a trigger and its emojis to the autoreact.")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,4 ,commands .BucketType .user )
    @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
    @commands .guild_only ()
    @commands .has_permissions (administrator =True )
    async def add (self ,ctx ,trigger :str ,*,emojis :str ):
        if len (trigger .split ())>1 :
            await self.send_message(ctx, title=f"{E.ERROR} | Invalid Trigger", description="Triggers can only be one word.")
            return

        # Messages are compared in lower case.
        trigger =trigger .strip ().lower ()
        emoji_list =EMOJI_RE .findall (emojis )
        if not emoji_list :
            await self.send_message(ctx, title=f"{E.ERROR} | No Emojis Found", description="Please provide at least one emoji to react with.")
            return

        if len (emoji_list )>10 :
            await self.send_message(ctx, title=f"{E.ERROR} | Too Many Emojis", description="You can only set up to **10** emojis per trigger.")
            return

        triggers =await self .get_triggers (ctx .guild .id )
        if len (triggers )>=10 :
            await self.send_message(ctx, title=f"{E.WARN} | Trigger Limit Reached", description="You can only set up to 10 triggers for auto-reactions in this guild.")
            return

        if await self .trigger_exists (ctx .guild .id ,trigger ):
            await self.send_message(ctx, title=f"{E.WARN} | Trigger Exists", description=f"The trigger '{trigger}' already exists. Remove it before adding it again.")
            return

        await write_triggers ("INSERT INTO autoreact (guild_id, trigger, emojis) VALUES (?, ?, ?)",
        (ctx .guild .id ,trigger ," ".join (emoji_list )))

        await self.send_message(ctx, title=f"{E.VERIFIED}| Trigger Added", description=f"Successfully added trigger '{trigger}' with emojis {', '.join(emoji_list)}.")

    @react .command (name ="remove",aliases =["clear","delete"],help ="Removes a trigger and its emojis from the autoreact.")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,4 ,commands .BucketType .user )
    @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
    @commands .guild_only ()
    @commands .has_permissions (administrator =True )
    async def remove (self ,ctx ,trigger :str ):
        stored =await self .trigger_exists (ctx .guild .id ,trigger .strip ().lower ())
        if not stored :
            await self.send_message(ctx, title=f"{E.ERROR} | Trigger Not Found", description=f"The trigger '{trigger}' does not exist.")
            return

        await write_triggers ("DELETE FROM autoreact WHERE guild_id = ? AND trigger = ?",(ctx .guild .id ,stored ))

        await self.send_message(ctx, title=f"{E.VERIFIED}| Trigger Removed", description=f"Successfully removed trigger '{trigger}'.")

    @react .command (name ="list",aliases =["show","config"],help ="Lists all the triggers and their emojis in the autoreact module.")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,4 ,commands .BucketType .user )
    @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
    @commands .guild_only ()
    @commands .has_permissions (administrator =True )
    async def list (self ,ctx ):
        triggers =await self .get_triggers (ctx .guild .id )
        if not triggers :
            await self.send_message(ctx, title="No Triggers Set", description="There are no auto-reaction triggers set in this guild.")
            return

        trigger_list ="\n".join ([f"{t[0]}: {t[1]}"for t in triggers ])
        await self.send_message(ctx, title="Auto-Reaction Triggers", description=trigger_list)

    @react .command (name ="reset",help ="Resets all the triggers and their emojis in the autoreact module.")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,4 ,commands .BucketType .user )
    @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
    @commands .guild_only ()
    @commands .has_permissions (administrator =True )
    async def reset (self ,ctx ):
        triggers =await self .get_triggers (ctx .guild .id )
        if not triggers :
            await self.send_message(ctx, title=f"{E.ERROR} | No Triggers Set", description="There are no auto-reaction triggers set to reset.")
            return

        await write_triggers ("DELETE FROM autoreact WHERE guild_id = ?",(ctx .guild .id ,))

        await self.send_message(ctx, title=f"{E.VERIFIED}| All Triggers Reseted", description="Successfully removed all auto-reaction triggers.")

async def setup (bot ):
    await bot .add_cog (AutoReaction (bot ))
