import asyncio
import discord
from discord .ext import commands
import aiosqlite
import os
import time
from typing import Optional
from utils.emojis import E
from utils .Tools import *
from core.v2 import V2

black1 =0
black2 =0
black3 =0

DB_PATH ="db/afk.db"
NO_PINGS =discord .AllowedMentions .none ()
REPLY_COOLDOWN =10  # seconds, per AFK user and channel
DM_COOLDOWN =30  # seconds, per AFK user

class afk (commands .Cog ):

    def __init__ (self ,client ,*args ,**kwargs ):
        self .client =client
        self .db_lock =asyncio .Lock ()
        self .afk_users =None
        self .cooldowns ={}
        self .client .loop .create_task (self .initialize_db ())

    async def initialize_db (self ):
        os .makedirs (os .path .dirname (DB_PATH ),exist_ok =True )
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ("""
                CREATE TABLE IF NOT EXISTS afk (
                    user_id INTEGER PRIMARY KEY,
                    AFK TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    time INTEGER NOT NULL,
                    mentions INTEGER NOT NULL,
                    dm TEXT NOT NULL
                )
            """)
            await db .execute ("""
                CREATE TABLE IF NOT EXISTS afk_guild (
                    user_id INTEGER NOT NULL,
                    guild_id INTEGER NOT NULL,
                    PRIMARY KEY (user_id, guild_id)
                )
            """)
            await db .commit ()

    async def get_afk_users (self ):
        """{user_id: data} for everyone who is AFK. Cached: it is read for every message."""
        if self .afk_users is None :
            async with self .db_lock :
                if self .afk_users is None :
                    async with aiosqlite .connect (DB_PATH )as db :
                        cursor =await db .execute ("SELECT user_id, reason, time, mentions, dm FROM afk WHERE AFK = 'True'")
                        loaded ={row [0 ]:{"reason":row [1 ],"time":row [2 ],"mentions":row [3 ],"dm":row [4 ],"guilds":set ()}for row in await cursor .fetchall ()}
                        cursor =await db .execute ("SELECT g.user_id, g.guild_id FROM afk_guild g JOIN afk a ON a.user_id = g.user_id WHERE a.AFK = 'True'")
                        for user_id ,guild_id in await cursor .fetchall ():
                            loaded [user_id ]["guilds"].add (guild_id )
                    self .afk_users =loaded
        return self .afk_users

    async def set_afk (self ,user_id ,guild_id ,reason ,dm_status ):
        users =await self .get_afk_users ()
        async with self .db_lock :
            now =int (time .time ())
            active =users .get (user_id )
            async with aiosqlite .connect (DB_PATH )as db :
                if not active :
                    # Rows left from earlier would show this AFK in servers where it was not set.
                    await db .execute ("DELETE FROM afk_guild WHERE user_id = ?",(user_id ,))
                await db .execute ("INSERT OR REPLACE INTO afk (user_id, AFK, reason, time, mentions, dm) VALUES (?, 'True', ?, ?, 0, ?)",(user_id ,reason ,now ,dm_status ))
                await db .execute ("INSERT OR IGNORE INTO afk_guild (user_id, guild_id) VALUES (?, ?)",(user_id ,guild_id ))
                await db .commit ()
            guilds =active ["guilds"]if active else set ()
            users [user_id ]={"reason":reason ,"time":now ,"mentions":0 ,"dm":dm_status ,"guilds":guilds |{guild_id }}

    async def clear_afk (self ,user_id ):
        async with self .db_lock ,aiosqlite .connect (DB_PATH )as db :
            await db .execute ("UPDATE afk SET AFK = 'False', reason = 'None' WHERE user_id = ?",(user_id ,))
            await db .execute ("DELETE FROM afk_guild WHERE user_id = ?",(user_id ,))
            await db .commit ()

    def on_cooldown (self ,key ,seconds ):
        """True if ``key`` was used less than ``seconds`` ago; otherwise starts its cooldown."""
        now =time .monotonic ()
        if self .cooldowns .get (key ,0 )>now :
            return True
        if len (self .cooldowns )>1000 :
            self .cooldowns ={k :until for k ,until in self .cooldowns .items ()if until >now }
        self .cooldowns [key ]=now +seconds
        return False

    async def time_formatter (self ,seconds :float ):
        minutes ,seconds =divmod (int (seconds ),60 )
        hours ,minutes =divmod (minutes ,60 )
        days ,hours =divmod (hours ,24 )
        tmp =((str (days )+" days, ")if days else "")+((str (hours )+" hours, ")if hours else "")+((str (minutes )+" minutes, ")if minutes else "")+((str (seconds )+" seconds, ")if seconds else "")
        return tmp [:-2 ]

    @commands .Cog .listener ()
    async def on_message (self ,message ):
        try :
            if message .author .bot or not message .guild :
                return

            afk_users =await self .get_afk_users ()
            afk_data =afk_users .get (message .author .id )

            if afk_data and message .guild .id in afk_data ["guilds"]:
                afk_users .pop (message .author .id )
                await self .clear_afk (message .author .id )
                been_afk_for =await self .time_formatter (int (time .time ())-int (afk_data ["time"]))

                welcome_message = f"👋 **{message.author.display_name} Welcome Back!**\nI removed your AFK\n**Total Mentions:** {afk_data['mentions']}\n**AFK Duration:** {been_afk_for or '0 seconds'}"
                try :
                    await message .reply (view=V2.simple(welcome_message),allowed_mentions =NO_PINGS )
                except discord .HTTPException :
                    print (f"(AFK module) Could not reply in channel: {message.channel.id}")

            lines =[]
            for user_mention in message .mentions :
                afk_data =afk_users .get (user_mention .id )
                if not afk_data or message .guild .id not in afk_data ["guilds"]:
                    continue

                afk_data ["mentions"]+=1
                async with self .db_lock ,aiosqlite .connect (DB_PATH )as db :
                    await db .execute ("UPDATE afk SET mentions = ? WHERE user_id = ?",(afk_data ["mentions"],user_mention .id ))
                    await db .commit ()

                if not self .on_cooldown (("reply",message .channel .id ,user_mention .id ),REPLY_COOLDOWN ):
                    lines .append (f"💤 **<@{user_mention.id}>** went AFK <t:{afk_data['time']}:R>\n**Reason:** {V2._clamp(afk_data['reason'], 1000)}")

                if afk_data ["dm"]=='True'and not self .on_cooldown (("dm",user_mention .id ),DM_COOLDOWN ):
                    embed =discord .Embed (description =f'You were mentioned in **{message.guild.name}** by **{message.author}**',color =discord .Color .from_rgb (black1 ,black2 ,black3 ))
                    embed .add_field (name ="Total mentions:",value =afk_data ["mentions"],inline =False )
                    embed .add_field (name ="Message:",value =message .content ,inline =False )
                    embed .add_field (name ="Jump Message:",value =f"[Jump to message]({message.jump_url})",inline =False )
                    try :
                        await user_mention.send(view=V2.embed_to_v2(embed))
                    except discord .HTTPException :
                        print (f"(AFK module) Could not DM user: {user_mention.id}")

            if lines :
                # One reply for all of them. The reason is user text, so it must not ping anyone.
                try :
                    await message .reply (view=V2.simple("\n\n".join(lines)),allowed_mentions =NO_PINGS )
                except discord .HTTPException :
                    print (f"(AFK module) Could not reply in channel: {message.channel.id}")
        except Exception as e :
            print (f"Ignoring exception in on_message: {e}")

    @commands .hybrid_command (description ="Shows an AFK status when you're mentioned")
    @blacklist_check ()
    @ignore_check ()
    @commands .guild_only ()
    @commands .cooldown (1 ,2 ,commands .BucketType .user )
    async def afk (self ,ctx ,*,reason =None ):
        if not reason :
            reason ="I am afk :)"

        if any (invite in reason .lower ()for invite in ['discord.gg','gg/']):
            emd =discord .Embed (description =f"{E.WARN} | You can't advertise Serve Invite in the AFK reason",color =0x0c0606 )
            return await ctx.send(view=V2.embed_to_v2(emd))

        view = discord.ui.LayoutView()
        container = discord.ui.Container(accent_color=None)

        container.add_item(discord.ui.TextDisplay(f"💤 **AFK Settings**\n**User:** {ctx.author.mention}\n**Reason:** {reason}\n**Should I DM you when mentioned?**"))

        button_row = discord.ui.ActionRow()

        yes_button = discord.ui.Button(
            label="Yes",
            style=discord.ButtonStyle.success,
            custom_id="afk_dm_yes"
        )

        no_button = discord.ui.Button(
            label="No",
            style=discord.ButtonStyle.secondary,
            custom_id="afk_dm_no"
        )

        button_row.add_item(yes_button)
        button_row.add_item(no_button)

        async def button_callback(interaction: discord.Interaction):
            if interaction.user != ctx.author:
                return await interaction.response.send_message(view=V2.simple("You can't use these buttons."), ephemeral=True)

            dm_status = 'True' if interaction.data['custom_id'] == 'afk_dm_yes' else 'False'

            await self.set_afk(ctx.author.id, ctx.guild.id, reason, dm_status)

            success_view = discord.ui.LayoutView()
            success_container = discord.ui.Container(accent_color=None)

            success_message = f"{E.VERIFIED} **AFK Activated**\n**Reason:** {reason}\n**DM on mentions:** {'Yes' if dm_status == 'True' else 'No'}\n**Time set:** <t:{int(time.time())}:R>"
            success_container.add_item(discord.ui.TextDisplay(success_message))

            success_view.add_item(success_container)
            await interaction.response.edit_message(view=success_view, allowed_mentions=NO_PINGS)

        yes_button.callback = button_callback
        no_button.callback = button_callback

        container.add_item(button_row)
        view.add_item(container)

        await ctx.reply(view=view, allowed_mentions=NO_PINGS)
