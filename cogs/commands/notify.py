import discord
from discord .ext import commands
import aiosqlite
from utils.emojis import E
from utils .Tools import *
from core.v2 import V2

class NotifCommands (commands .Cog ):
    CREATE_TABLE ='''CREATE TABLE IF NOT EXISTS {} (
                                id INTEGER PRIMARY KEY AUTOINCREMENT,
                                guild_id INTEGER,
                                type TEXT NOT NULL,
                                role_id INTEGER NOT NULL,
                                channel_id INTEGER NOT NULL,
                                UNIQUE (guild_id, type))'''

    def __init__ (self ,bot ):
        self .bot =bot
        self .db_path ="db/notify.db"
        self .loop_task =self .bot .loop .create_task (self .setup_db ())

    async def setup_db (self ):
        async with aiosqlite .connect (self .db_path )as db :
            await db .execute (self .CREATE_TABLE .format ("notifications"))
            async with db .execute ('PRAGMA table_info(notifications)')as cursor :
                columns ={row [1 ]for row in await cursor .fetchall ()}
            if "guild_id"not in columns :
                # Old databases allowed one twitch/youtube row for the whole bot. SQLite cannot
                # drop that UNIQUE in place, so copy the rows into the per-server table.
                await db .execute ('BEGIN IMMEDIATE')
                try :
                    await db .execute (self .CREATE_TABLE .format ("notifications_new"))
                    await db .execute ('INSERT INTO notifications_new (id, guild_id, type, role_id, channel_id) SELECT id, NULL, type, role_id, channel_id FROM notifications')
                    await db .execute ('DROP TABLE notifications')
                    await db .execute ('ALTER TABLE notifications_new RENAME TO notifications')
                except Exception :
                    await db .rollback ()
                    raise
            await db .commit ()

    @commands .Cog .listener ()
    async def on_ready (self ):
        """Rows from before the per-server change have no guild: look it up through their channel."""
        await self .loop_task
        async with aiosqlite .connect (self .db_path )as db :
            async with db .execute ('SELECT id, channel_id FROM notifications WHERE guild_id IS NULL')as cursor :
                rows =await cursor .fetchall ()
            for row_id ,channel_id in rows :
                channel =self .bot .get_channel (channel_id )
                if channel :
                    await db .execute ('UPDATE OR IGNORE notifications SET guild_id = ? WHERE id = ?',(channel .guild .id ,row_id ))
            await db .commit ()

    async def set_notification (self ,ctx ,name ,role ,channel ):
        async with aiosqlite .connect (self .db_path )as db :
            async with db .execute ('SELECT 1 FROM notifications WHERE guild_id = ? AND type = ?',(ctx .guild .id ,name .lower ()))as existing :
                row =await existing .fetchone ()
                if row :
                    await ctx.reply(view=V2.simple(f'{name} notification already set. Remove it first.', title=f'{E.WARN} Access Denied', color=0))
                    return

            await db .execute ('INSERT INTO notifications (guild_id, type, role_id, channel_id) VALUES (?, ?, ?, ?)',(ctx .guild .id ,name .lower (),role .id ,channel .id ))
            await db .commit ()
            await ctx.reply(view=V2.simple(f'{name} notifications set for {role.mention} in {channel.mention}.', title=f'{E.VERIFIED}Success', color=0))

    @commands .group (invoke_without_command =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (administrator =True )
    async def setnotif (self ,ctx ):
        embed =discord .Embed (title =f"{E.ANNOUNCEMENT} Notification Commands",color =0x000000 )
        embed .add_field (name ="Subcommands",value ="twitch, youtube, list, reset")
        await ctx.send(view=V2.embed_to_v2(embed))

    @setnotif .command ()
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (administrator =True )
    async def twitch (self ,ctx ,role :discord .Role ,channel :discord .TextChannel ):
        await self .set_notification (ctx ,"Twitch",role ,channel )

    @setnotif .command ()
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (administrator =True )
    async def youtube (self ,ctx ,role :discord .Role ,channel :discord .TextChannel ):
        await self .set_notification (ctx ,"YouTube",role ,channel )

    @setnotif .command ()
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (administrator =True )
    async def list (self ,ctx ):
        async with aiosqlite .connect (self .db_path )as db :
            async with db .execute ('SELECT type, role_id, channel_id FROM notifications WHERE guild_id = ?',(ctx .guild .id ,))as cursor :
                rows =await cursor .fetchall ()
                if not rows :
                    await ctx.reply(view=V2.simple('No Twitch and YouTube notification channels set.', color=16711680))
                    return

            embed =discord .Embed (title ="Current Notification Settings",color =0x000000 )
            for row in rows :
                notif_type =row [0 ].capitalize ()
                role =ctx .guild .get_role (row [1 ])
                channel =ctx .guild .get_channel (row [2 ])
                if role and channel :
                    embed .add_field (name =f"{notif_type} Notifications",value =f"Role: {role.mention} | Channel: {channel.mention}",inline =False )
                else :
                    embed .add_field (name =f"{notif_type} Notifications",value ="Role or Channel not found",inline =False )

            await ctx.reply(view=V2.embed_to_v2(embed))

    @setnotif .command ()
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (administrator =True )
    async def reset (self ,ctx ):
        async with aiosqlite .connect (self .db_path )as db :
            await db .execute ('DELETE FROM notifications WHERE guild_id = ? AND type IN (?, ?)',(ctx .guild .id ,'twitch','youtube'))
            await db .commit ()
            await ctx.send(view=V2.simple('Twitch and YouTube notifications have been reset.', title=f'{E.VERIFIED}Success', color=65280))

    @commands .Cog .listener ()
    async def on_presence_update (self ,before ,after ):

        streaming =next ((activity for activity in after .activities if isinstance (activity ,discord .Streaming )),None )

        # Only the change from "not streaming" to "streaming" is a new stream; every other
        # presence update (status, game, title) must not ping again.
        already_live =any (isinstance (activity ,discord .Streaming )for activity in before .activities )

        if streaming and not already_live :
            url =(streaming .url or "").lower ()
            stream_type ="twitch"if "twitch"in url else "youtube"if "youtube"in url else None
            if stream_type :
                async with aiosqlite .connect (self .db_path )as db :
                    async with db .execute ('SELECT role_id, channel_id FROM notifications WHERE guild_id = ? AND type = ?',(after .guild .id ,stream_type ))as cursor :
                        row =await cursor .fetchone ()
                        if row :
                            role_id ,channel_id =row
                            role =after .guild .get_role (role_id )
                            channel =after .guild .get_channel (channel_id )

                            if role and channel :
                                embed =discord .Embed (
                                title =f"{after.display_name} is now live!",
                                description =f"{after.mention} is now streaming on {stream_type.capitalize()}.",
                                color =0x000000
                                )
                                embed .add_field (name ="Stream Title",value =streaming .name or "Untitled stream",inline =False )
                                embed .add_field (name ="Watch here",value =streaming .url ,inline =False )
                                await channel.send(view=V2.with_content(V2.embed_to_v2(embed), role.mention), allowed_mentions=discord.AllowedMentions(everyone=False, users=True, roles=[role], replied_user=False))
