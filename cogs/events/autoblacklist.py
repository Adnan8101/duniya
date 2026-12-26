import discord
from core import Bot ,Cog
from discord .ext import commands
import aiosqlite
from datetime import datetime
from utils.emojis import E
from utils.config import OWNER_IDS ,SUPPORT_LINK
from core.v2 import V2


def appeal_text() -> str:
    if not SUPPORT_LINK:
        return ""
    return f"If you believe this is a mistake, please contact our [Support Server]({SUPPORT_LINK}) with any proof if possible."

class AutoBlacklist (Cog ):
    def __init__ (self ,client :Bot ):
        self .client =client
        self .spam_cd_mapping =commands .CooldownMapping .from_cooldown (5 ,5 ,commands .BucketType .member )
        self .spam_command_mapping =commands .CooldownMapping .from_cooldown (6 ,10 ,commands .BucketType .member )
        self .db_path ='db/block.db'
        self .client .loop .create_task (self .setup_database ())

    async def setup_database (self ):
        async with aiosqlite .connect (self .db_path )as db :
            await db .execute ('''
                CREATE TABLE IF NOT EXISTS user_blacklist (
                    user_id INTEGER PRIMARY KEY,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            await db .execute ('''
                CREATE TABLE IF NOT EXISTS guild_blacklist (
                    guild_id INTEGER PRIMARY KEY,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            await db .execute ('''
                CREATE TABLE IF NOT EXISTS guild_settings (
                    guild_id INTEGER PRIMARY KEY,
                    channel_id INTEGER
                )
            ''')
            await db .commit ()

    async def add_to_blacklist (self ,user_id ):
        """Blacklist a user. Returns False if they already were."""
        async with aiosqlite .connect (self .db_path )as db :
            cursor =await db .execute ("INSERT OR IGNORE INTO user_blacklist (user_id, timestamp) VALUES (?, ?)",(user_id ,datetime .utcnow ()))
            await db .commit ()
            return cursor .rowcount >0

    @commands .Cog .listener ()
    async def on_message (self ,message ):
        # Only messages that are nothing but a mention of the bot. Ordinary chat never counts.
        if message .author .bot or message .webhook_id or message .author .id in OWNER_IDS :
            return
        bot_id =self .client .user .id
        if message .content .strip ()not in (f'<@{bot_id}>',f'<@!{bot_id}>'):
            return

        bucket =self .spam_cd_mapping .get_bucket (message )
        if bucket .update_rate_limit ()and await self .add_to_blacklist (message .author .id ):
            embed =discord .Embed (
            title =f"{E.WARN} User Blacklisted",
            description =f"**{message.author.mention} has been blacklisted for repeatedly mentioning me. {appeal_text()}**",
            color =0x000000
            )
            await message.channel.send(view=V2.embed_to_v2(embed))

    @commands .Cog .listener ()
    async def on_command (self ,ctx ):
        if ctx .author .bot or ctx .author .id in OWNER_IDS :
            return

        bucket =self .spam_command_mapping .get_bucket (ctx .message )
        if bucket .update_rate_limit ()and await self .add_to_blacklist (ctx .author .id ):
            embed =discord .Embed (
            title =f"{E.WARN} User Blacklisted",
            description =f"**{ctx.author.mention} has been blacklisted for spamming commands. {appeal_text()}**",
            color =0x000000
            )
            await ctx.reply(view=V2.embed_to_v2(embed))
