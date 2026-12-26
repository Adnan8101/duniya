import discord
import aiosqlite
from discord .ext import commands
from discord import ui
from utils .Tools import blacklist_check ,ignore_check
import asyncio
import time
from utils.emojis import E
from core.v2 import V2

class Media (commands .Cog ):
    def __init__ (self ,client ):
        self .client =client
        self .last_notice ={}
        self ._channels =None
        self ._bypass =set ()
        self ._load_lock =asyncio .Lock ()
        self .client .loop .create_task (self .set_db ())

    async def set_db (self ):
        async with aiosqlite .connect ('db/media.db')as db :
            await db .execute ('''
                CREATE TABLE IF NOT EXISTS media_channels (
                    guild_id INTEGER PRIMARY KEY,
                    channel_id INTEGER NOT NULL
                )
            ''')
            await db .execute ('''
                CREATE TABLE IF NOT EXISTS media_bypass (
                    guild_id INTEGER,
                    user_id INTEGER,
                    PRIMARY KEY (guild_id, user_id)
                )
            ''')
            await db .commit ()

    async def load_settings (self ):
        """Fill the in-memory copy that on_message reads; every write below keeps it current."""
        async with self ._load_lock :
            if self ._channels is not None :
                return
            await self .set_db ()
            async with aiosqlite .connect ('db/media.db')as db :
                async with db .execute ('SELECT guild_id, user_id FROM media_bypass')as cursor :
                    self ._bypass =set (await cursor .fetchall ())
                async with db .execute ('SELECT guild_id, channel_id FROM media_channels')as cursor :
                    self ._channels =dict (await cursor .fetchall ())

    @commands .hybrid_group (name ="media",help ="Setup Media channel, Media channel will not allow users to send messages other than media files.",invoke_without_command =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,3 ,commands .BucketType .user )
    async def media (self ,ctx ):
        if ctx .subcommand_passed is None :
            await ctx .send_help (ctx .command )
            ctx .command .reset_cooldown (ctx )

    @media .command (name ="setup",aliases =["set","add"],help ="Sets up a media-only channel for the server")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,3 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def setup (self ,ctx ,*,channel :discord .TextChannel ):
        await self .load_settings ()
        async with aiosqlite .connect ('db/media.db')as db :
            async with db .execute ('SELECT channel_id FROM media_channels WHERE guild_id = ?',(ctx .guild .id ,))as cursor :
                result =await cursor .fetchone ()
                if result :

                    error_view = ui.LayoutView()
                    error_container = ui.Container(
                        ui.TextDisplay(f"{E.ERROR} **Media Channel Setup**\n\nA media channel is already set. Please remove it before setting a new one."),
                        accent_color=None
                    )
                    error_view.add_item(error_container)
                    await ctx .reply (view=error_view)
                    return

            await db .execute ('INSERT INTO media_channels (guild_id, channel_id) VALUES (?, ?)',(ctx .guild .id ,channel .id ))
            await db .commit ()
            self ._channels [ctx .guild .id ]=channel .id

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)

        container.add_item(ui.TextDisplay(f"# {E.VERIFIED} Media Channel Setup"))
        container.add_item(ui.Separator())

        success_msg = f"Successfully set {channel.mention} as the media-only channel."
        container.add_item(ui.TextDisplay(success_msg))

        container.add_item(ui.Separator())

        note_msg = "⚠️ **Important:** Make sure to grant me \"Manage Messages\" permission for functioning of media channel."
        container.add_item(ui.TextDisplay(note_msg))

        view.add_item(container)
        await ctx .reply (view=view)

    @media .command (name ="remove",aliases =["reset","delete"],help ="Removes the current media-only channel")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,3 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def remove (self ,ctx ):
        await self .load_settings ()
        async with aiosqlite .connect ('db/media.db')as db :
            async with db .execute ('SELECT channel_id FROM media_channels WHERE guild_id = ?',(ctx .guild .id ,))as cursor :
                result =await cursor .fetchone ()
                if not result :

                    error_view = ui.LayoutView()
                    error_container = ui.Container(
                        ui.TextDisplay(f"{E.ERROR} **Media Channel Remove**\n\nThere is no media-only channel set for this server."),
                        accent_color=None
                    )
                    error_view.add_item(error_container)
                    await ctx .reply (view=error_view)
                    return

            await db .execute ('DELETE FROM media_channels WHERE guild_id = ?',(ctx .guild .id ,))
            await db .commit ()
            self ._channels .pop (ctx .guild .id ,None )

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)

        container.add_item(ui.TextDisplay(f"# {E.VERIFIED} Media Channel Removed"))
        container.add_item(ui.Separator())

        container.add_item(ui.TextDisplay("Successfully removed the media-only channel."))

        view.add_item(container)
        await ctx .reply (view=view)

    @media .command (name ="config",aliases =["settings","show"],help ="Shows the configured media-only channel")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,3 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def config (self ,ctx ):
        async with aiosqlite .connect ('db/media.db')as db :
            async with db .execute ('SELECT channel_id FROM media_channels WHERE guild_id = ?',(ctx .guild .id ,))as cursor :
                result =await cursor .fetchone ()
                if not result :

                    error_view = ui.LayoutView()
                    error_container = ui.Container(
                        ui.TextDisplay(f"{E.ERROR} **Media Channel Configuration**\n\nThere is no media-only channel set for this server."),
                        accent_color=None
                    )
                    error_view.add_item(error_container)
                    await ctx .reply (view=error_view)
                    return

        channel =self .client .get_channel (result [0 ])
        if not channel:

            error_view = ui.LayoutView()
            error_container = ui.Container(
                ui.TextDisplay(f"{E.ERROR} **Channel Not Found**\n\nThe configured media channel has been deleted. Please set up a new one."),
                accent_color=None
            )
            error_view.add_item(error_container)
            await ctx .reply (view=error_view)
            return

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)

        container.add_item(ui.TextDisplay("# 📺 Media Channel Configuration"))
        container.add_item(ui.Separator())

        channel_info = f"**Configured Channel:** {channel.mention}\n**Channel ID:** `{channel.id}`"
        container.add_item(ui.TextDisplay(channel_info))

        view.add_item(container)
        await ctx .reply (view=view)

    @media .group (name ="bypass",help ="Add/Remove user to bypass in Media only channel, Bypassed users can send messages in Media channel.",invoke_without_command =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,3 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def bypass (self ,ctx ):
        if ctx .subcommand_passed is None :
            await ctx .send_help (ctx .command )
            ctx .command .reset_cooldown (ctx )

    @bypass .command (name ="add",help ="Adds a user to the bypass list")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,3 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def bypass_add (self ,ctx ,user :discord .Member ):
        await self .load_settings ()
        async with aiosqlite .connect ('db/media.db')as db :
            async with db .execute ('SELECT COUNT(*) FROM media_bypass WHERE guild_id = ?',(ctx .guild .id ,))as cursor :
                count =await cursor .fetchone ()
                if count [0 ]>=25 :

                    error_view = ui.LayoutView()
                    error_container = ui.Container(
                        ui.TextDisplay(f"{E.ERROR} **Bypass List Full**\n\nThe bypass list can only hold up to 25 users."),
                        accent_color=None
                    )
                    error_view.add_item(error_container)
                    await ctx .reply (view=error_view)
                    return

            async with db .execute ('SELECT 1 FROM media_bypass WHERE guild_id = ? AND user_id = ?',(ctx .guild .id ,user .id ))as cursor :
                result =await cursor .fetchone ()
                if result :

                    error_view = ui.LayoutView()
                    error_container = ui.Container(
                        ui.TextDisplay(f"{E.ERROR} **User Already Bypassed**\n\n{user.mention} is already in the bypass list."),
                        accent_color=None
                    )
                    error_view.add_item(error_container)
                    await ctx .reply (view=error_view)
                    return

            await db .execute ('INSERT INTO media_bypass (guild_id, user_id) VALUES (?, ?)',(ctx .guild .id ,user .id ))
            await db .commit ()
            self ._bypass .add ((ctx .guild .id ,user .id ))

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)

        container.add_item(ui.TextDisplay(f"# {E.VERIFIED} User Added to Bypass"))
        container.add_item(ui.Separator())

        success_msg = f"**User:** {user.mention}\n**Status:** Added to bypass list\n**Can now:** Send messages in media channel"
        if user.avatar:
            container.add_item(
                ui.Section(
                    ui.TextDisplay(success_msg),
                    accessory=ui.Thumbnail(user.avatar.url)
                )
            )
        else:
            container.add_item(ui.TextDisplay(success_msg))

        view.add_item(container)
        await ctx .reply (view=view)

    @bypass .command (name ="remove",help ="Removes a user from the bypass list")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,3 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def bypass_remove (self ,ctx ,user :discord .Member ):
        await self .load_settings ()
        async with aiosqlite .connect ('db/media.db')as db :
            async with db .execute ('SELECT 1 FROM media_bypass WHERE guild_id = ? AND user_id = ?',(ctx .guild .id ,user .id ))as cursor :
                result =await cursor .fetchone ()
                if not result :

                    error_view = ui.LayoutView()
                    error_container = ui.Container(
                        ui.TextDisplay(f"{E.ERROR} **User Not in Bypass List**\n\n{user.mention} is not in the bypass list."),
                        accent_color=None
                    )
                    error_view.add_item(error_container)
                    await ctx .reply (view=error_view)
                    return

            await db .execute ('DELETE FROM media_bypass WHERE guild_id = ? AND user_id = ?',(ctx .guild .id ,user .id ))
            await db .commit ()
            self ._bypass .discard ((ctx .guild .id ,user .id ))

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)

        container.add_item(ui.TextDisplay(f"# {E.VERIFIED} User Removed from Bypass"))
        container.add_item(ui.Separator())

        success_msg = f"**User:** {user.mention}\n**Status:** Removed from bypass list\n**Restriction:** Can no longer send messages in media channel"
        if user.avatar:
            container.add_item(
                ui.Section(
                    ui.TextDisplay(success_msg),
                    accessory=ui.Thumbnail(user.avatar.url)
                )
            )
        else:
            container.add_item(ui.TextDisplay(success_msg))

        view.add_item(container)
        await ctx .reply (view=view)

    @bypass .command (name ="show",aliases =["list","view"],help ="Shows the bypass list")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,3 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def bypass_show (self ,ctx ):
        async with aiosqlite .connect ('db/media.db')as db :
            async with db .execute ('SELECT user_id FROM media_bypass WHERE guild_id = ?',(ctx .guild .id ,))as cursor :
                result =await cursor .fetchall ()
                if not result :

                    view = ui.LayoutView()
                    container = ui.Container(accent_color=None)

                    container.add_item(ui.TextDisplay("# 📋 Media Bypass List"))
                    container.add_item(ui.Separator())

                    container.add_item(ui.TextDisplay(f"{E.ERROR} **No Users Found**\n\nThere are no users in the bypass list."))

                    view.add_item(container)
                    await ctx .reply (view=view)
                    return

        users =[f"<@{user_id}>"for user_id ,in result ]
        user_mentions ="\n".join (users )

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)

        container.add_item(ui.TextDisplay("# 📋 Media Bypass List"))
        container.add_item(ui.Separator())

        count_info = f"**Total Users:** {len(result)}/25"
        container.add_item(ui.TextDisplay(count_info))

        container.add_item(ui.Separator())

        container.add_item(ui.TextDisplay(f"**Bypassed Users:**\n{user_mentions}"))

        container.add_item(ui.Separator())

        footer_info = "*These users can send messages in the media-only channel.*"
        container.add_item(ui.TextDisplay(footer_info))

        view.add_item(container)
        await ctx .reply (view=view)

    @commands .Cog .listener ()
    async def on_message (self ,message ):
        if message .author .bot or not message .guild :
            return

        if self ._channels is None :
            await self .load_settings ()

        if self ._channels .get (message .guild .id )!=message .channel .id :
            return
        if (message .guild .id ,message .author .id )in self ._bypass or message .attachments :
            return

        try :
            await message .delete ()
        except discord .HTTPException :
            return

        # The notice stays up for 5 seconds; someone spamming text does not need another one.
        now =time .time ()
        key =(message .channel .id ,message .author .id )
        repeated =now -self .last_notice .get (key ,0 )<5
        self .last_notice ={k :sent for k ,sent in self .last_notice .items ()if now -sent <5 }
        if repeated :
            return
        self .last_notice [key ]=now
        try :
            await message .channel .send (view=V2.simple(f"{message.author.mention} This channel is configured for Media only. Please send only media files."),
            delete_after =5
            )
        except discord .HTTPException :
            pass
