import discord

from discord .ext import commands

import aiosqlite
from utils.emojis import E
from core.v2 import V2
from cogs.antinuke._base import invalidate_settings

class Unblacklist (commands .Cog ):

    def __init__ (self ,bot ):

        self .bot =bot

        self .db_path ="db/block.db"
        self .bot .loop .create_task (self .setup_database ())

    async def setup_database (self ):
        async with aiosqlite .connect (self .db_path )as db :
            await db .execute ('''
                CREATE TABLE IF NOT EXISTS guild_blacklist (
                    guild_id INTEGER PRIMARY KEY,
                    timestamp TIMESTAMP
                )
            ''')
            await db .commit ()

    @commands .command (name ="unblacklist")

    @commands .is_owner ()

    async def unblacklist (self ,ctx ,guild_id :int ):

        async with aiosqlite .connect (self .db_path )as db :

            await db .execute ("DELETE FROM guild_blacklist WHERE guild_id = ?",(guild_id ,))

            changes =db .total_changes

            await db .commit ()

        invalidate_settings (guild_id )

        if changes :

            await ctx .send (view=V2.simple(f"{E.VERIFIED} Unblacklisted guild with ID: `{guild_id}`"))

        else :

            await ctx .send (view=V2.simple(f"{E.ERROR} No blacklisted guild found with ID: `{guild_id}`"))

async def setup (bot ):

    await bot .add_cog (Unblacklist (bot ))
