import asyncio
import discord
from discord import ui
from discord .ext import commands
import aiosqlite
import os
from utils.emojis import E
from utils .Tools import *

DB_PATH ="db/autoresponder.db"

class AutoResponder (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .db_lock =asyncio .Lock ()
        self .responses =None  # {guild_id: {name: message}}
        self .bot .loop .create_task (self .initialize_db ())

    async def initialize_db (self ):
        if not os .path .exists (os .path .dirname (DB_PATH )):
            os .makedirs (os .path .dirname (DB_PATH ))
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ('''
                CREATE TABLE IF NOT EXISTS autoresponses (
                    guild_id INTEGER,
                    name TEXT,
                    message TEXT,
                    PRIMARY KEY (guild_id, name)
                )
            ''')
            await db .commit ()

    async def get_responses (self ,guild_id ):
        """The guild's autoresponders. Cached: they are read for every message."""
        if self .responses is None :
            async with self .db_lock ,aiosqlite .connect (DB_PATH )as db :
                cursor =await db .execute ("SELECT guild_id, name, message FROM autoresponses")
                loaded ={}
                for row_guild ,name ,message in await cursor .fetchall ():
                    loaded .setdefault (row_guild ,{})[name .lower ()]=message
                self .responses =loaded
                return loaded .get (guild_id ,{})
        return self .responses .get (guild_id ,{})

    async def write (self ,sql ,params ):
        async with self .db_lock ,aiosqlite .connect (DB_PATH )as db :
            await db .execute (sql ,params )
            await db .commit ()
            self .responses =None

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

    @commands .group (name ="autoresponder",invoke_without_command =True ,aliases =['ar'],help ="Manage autoresponders in the server.")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    async def _ar (self ,ctx ):
        if ctx .subcommand_passed is None :
            await ctx .send_help (ctx .command )
            ctx .command .reset_cooldown (ctx )

    @_ar .command (name ="create",help ="Create a new autoresponder.")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def _create (self ,ctx ,name ,*,message ):
        name_lower =name .lower ()
        responses =await self .get_responses (ctx .guild .id )
        if len (responses )>=20 :
            return await self.send_message(ctx, title=f"{E.WARN} | Limit Reached", description="You can only have up to 20 autoresponders in this server.")
        if name_lower in responses :
            return await self.send_message(ctx, title=f"{E.WARN} | Already Exists", description=f"An autoresponder named `{name}` already exists. Use `autoresponder edit` to change it.")

        await self .write ("INSERT INTO autoresponses (guild_id, name, message) VALUES (?, ?, ?)",(ctx .guild .id ,name_lower ,message ))
        await self.send_message(ctx, title=f"{E.VERIFIED}| Success", description=f"Created autoresponder `{name}` in {ctx.guild.name}")

    @_ar .command (name ="delete",help ="Delete an existing autoresponder.")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def _delete (self ,ctx ,name ):
        name_lower =name .lower ()
        if name_lower not in await self .get_responses (ctx .guild .id ):
            return await self.send_message(ctx, title=f"{E.ERROR} | Not Found", description=f"There is no autoresponder named `{name}` in this server.")

        await self .write ("DELETE FROM autoresponses WHERE guild_id = ? AND LOWER(name) = ?",(ctx .guild .id ,name_lower ))
        await self.send_message(ctx, title=f"{E.VERIFIED}| Success", description=f"Deleted autoresponder `{name}` in {ctx.guild.name}")

    @_ar .command (name ="edit",help ="Edit an existing autoresponder.")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def _edit (self ,ctx ,name ,*,message ):
        name_lower =name .lower ()
        if name_lower not in await self .get_responses (ctx .guild .id ):
            return await self.send_message(ctx, title=f"{E.ERROR} | Not Found", description=f"There is no autoresponder named `{name}` in this server.")

        await self .write ("UPDATE autoresponses SET message = ? WHERE guild_id = ? AND LOWER(name) = ?",(message ,ctx .guild .id ,name_lower ))
        await self.send_message(ctx, title=f"{E.VERIFIED}| Success", description=f"Edited autoresponder `{name}` in {ctx.guild.name}")

    @_ar .command (name ="config",help ="List all autoresponders in the server.")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def _config (self ,ctx ):
        async with aiosqlite .connect (DB_PATH )as db :
            async with db .execute ("SELECT name FROM autoresponses WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                autoresponses =await cursor .fetchall ()

        if not autoresponses :
            return await self.send_message(ctx, description=f"There are no autoresponders in {ctx.guild.name}")

        view = ui.LayoutView(timeout=60.0)
        container = ui.Container(accent_color=None)
        container.add_item(ui.TextDisplay(f"# Autoresponders in {ctx.guild.name}"))
        container.add_item(ui.Separator())

        for i ,(name ,)in enumerate (autoresponses ,start =1 ):
            container.add_item(ui.TextDisplay(f"**Autoresponder [{i}]**\n{name}"))

        view.add_item(container)
        await ctx .send (view=view)

    @commands .Cog .listener ()
    async def on_message (self ,message ):
        # Never answer bots or webhooks: two bots answering each other would never stop.
        if message .author .bot or message .webhook_id or not message .guild :
            return

        response =(await self .get_responses (message .guild .id )).get (message .content .lower ())
        if response :
            await message .channel .send (response )

async def setup (bot ):
    await bot .add_cog (AutoResponder (bot ))
