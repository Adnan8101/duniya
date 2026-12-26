import discord
from discord .ext import commands
from discord import app_commands
import aiosqlite
import asyncio
import datetime
import hashlib
import re
from typing import Optional ,List ,Dict ,Any
import json
import io
from utils.emojis import E
from utils .tickets import (
get_ticket_channel ,get_ticket_role ,is_ticket_channel ,
user_has_support_role ,validate_ticket_data ,get_all_support_roles
)
from utils.logger import logger
from utils.Tools import blacklist_check, ignore_check
from core.v2 import V2

# How long a closed ticket channel stays before it is deleted.
AUTO_DELETE_SECONDS = 1800
CLOSED_TICKET = f"{E.ERROR} This ticket is already closed."

_not_blacklisted = blacklist_check().predicate
_not_ignored = ignore_check().predicate


def _attach_file(layout: discord.ui.LayoutView, filename: str) -> discord.ui.LayoutView:
    """Discord hides an uploaded file on a V2 message unless a component points at it."""
    layout.children[0].add_item(discord.ui.File(f"attachment://{filename}"))
    return layout


def _panel_emoji(emoji) -> str:
    """The emoji for a panel button/option, or the ticket emoji when it cannot be one."""
    text = emoji.strip() if isinstance(emoji, str) else ""
    if text.startswith('\\U'):
        try:
            text = text.encode().decode('unicode_escape')
        except UnicodeError:
            text = ""
    if re.fullmatch(r"<a?:\w{2,32}:\d{15,20}>", text) or (text and not text.isascii()):
        return text
    return "🎫"


async def _rename_channel(channel: discord.TextChannel, name: str, **kwargs):
    """Discord allows two renames per ten minutes; report that instead of hanging until it is over."""
    try:
        await asyncio.wait_for(channel.edit(name=name, **kwargs), timeout=10)
    except asyncio.TimeoutError:
        raise RuntimeError("Discord only allows two channel renames every 10 minutes. Please try again later.") from None

class AdvancedTicketSystem (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .cooldowns ={}
        self .panel_refresh_task =None
        self .closed_ticket_task =None

    async def cog_check (self ,ctx ):
        if ctx .guild is None :
            raise commands .NoPrivateMessage ()
        return await _not_blacklisted (ctx )and await _not_ignored (ctx )

    async def cog_load (self ):
        await self .setup_database ()

        # Registered by custom_id, so buttons on messages sent before a restart keep working.
        self .bot .add_view (TicketControlView ())
        self .bot .add_view (RatingSelectOnlyView ())
        self .bot .add_view (TicketAuthorInfoView ())

        await self .restore_persistent_panels ()
        self .panel_refresh_task =asyncio .create_task (self .auto_refresh_panels ())
        self .closed_ticket_task =asyncio .create_task (self .delete_closed_tickets ())

    async def restore_persistent_panels (self ):
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("SELECT guild_id, message_id, panel_type FROM ticket_panels")as cursor :
                    panels =await cursor .fetchall ()

            for guild_id ,message_id ,panel_type in panels :
                try :
                    categories =await self .get_panel_categories (guild_id )
                    self .bot .add_view (self .build_panel_view (categories ,guild_id ,panel_type ),message_id =message_id )
                except Exception as e :
                    logger .error ("TICKET",f"Error restoring panel {message_id}: {e}")

            if panels :
                logger .info ("TICKET",f"Restored {len(panels)} ticket panel(s)")

        except Exception as e :
            logger .error ("TICKET",f"Critical error restoring persistent panels: {e}")

    async def get_panel_categories (self ,guild_id :int ):
        async with aiosqlite .connect ("db/tickets.db")as db :
            async with db .execute ("""
                SELECT category_name, category_emoji FROM ticket_categories
                WHERE guild_id = ? ORDER BY category_name
            """,(guild_id ,))as cursor :
                rows =await cursor .fetchall ()
        return [(name ,emoji )for name ,emoji in rows if name and emoji ]or [("General","🎫")]

    def build_panel_view (self ,categories ,guild_id :int ,panel_type :str ):
        view_class =TicketButtonView if panel_type =="buttons"else TicketDropdownView
        return view_class (categories ,guild_id )

    async def cog_unload (self ):
        for task in (self .panel_refresh_task ,self .closed_ticket_task ):
            if task :
                task .cancel ()

    async def delete_closed_tickets (self ):
        """Delete closed ticket channels once their time is up, also after a restart."""
        await self .bot .wait_until_ready ()
        while True :
            try :
                async with aiosqlite .connect ("db/tickets.db")as db :
                    async with db .execute (
                    "SELECT channel_id, guild_id FROM ticket_instances WHERE delete_at <= ?",
                    (datetime .datetime .utcnow ().isoformat (),)
                    )as cursor :
                        due =await cursor .fetchall ()

                for channel_id ,guild_id in due :
                    guild =self .bot .get_guild (guild_id )
                    if guild is None or guild .unavailable :
                        continue

                    channel =guild .get_channel (channel_id )
                    if channel :
                        try :
                            await channel .delete (reason ="Ticket auto-deleted after closing")
                        except discord .NotFound :
                            pass
                        except discord .Forbidden :
                            logger .error ("TICKET",f"Missing permission to delete closed ticket channel {channel_id}")
                        except discord .HTTPException as e :
                            logger .error ("TICKET",f"Error auto-deleting closed ticket {channel_id}: {e}")
                            continue

                    async with aiosqlite .connect ("db/tickets.db")as db :
                        await db .execute ("UPDATE ticket_instances SET delete_at = NULL WHERE channel_id = ?",(channel_id ,))
                        await db .commit ()

            except Exception as e :
                logger .error ("TICKET",f"Error deleting closed tickets: {e}")

            await asyncio .sleep (60 )

    async def rebuild_table (self ,db ,table :str ,create_sql :str ):
        """Recreate a table with a new primary key, keeping every row. All or nothing."""
        async with db .execute (f"PRAGMA table_info({table})")as cursor :
            old_columns =[row [1 ]for row in await cursor .fetchall ()]

        await db .commit ()
        await db .execute ("BEGIN IMMEDIATE")
        try :
            await db .execute (f"ALTER TABLE {table} RENAME TO {table}_rebuild")
            await db .execute (create_sql )
            async with db .execute (f"PRAGMA table_info({table})")as cursor :
                shared =', '.join (row [1 ]for row in await cursor .fetchall ()if row [1 ]in old_columns )
            await db .execute (f"INSERT OR REPLACE INTO {table} ({shared}) SELECT {shared} FROM {table}_rebuild")
            await db .execute (f"DROP TABLE {table}_rebuild")
            await db .commit ()
        except Exception :
            await db .rollback ()
            raise

    async def setup_database (self ):
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :

                tickets_columns ={
                'channel_id':'INTEGER',
                'role_id':'INTEGER',
                'category_id':'INTEGER',
                'close_category_id':'INTEGER',
                'log_channel_id':'INTEGER',
                'ping_role_id':'INTEGER',
                'embed_title':"TEXT DEFAULT '🎫 Create a Support Ticket'",
                'embed_description':"TEXT DEFAULT 'Need help? Click the button below to create a ticket and our support team will assist you!'",
                'embed_footer':'TEXT',
                'embed_color':'INTEGER DEFAULT 0',
                'embed_image':'TEXT',
                'embed_thumbnail':'TEXT',
                }
                create_tickets ="CREATE TABLE IF NOT EXISTS tickets (guild_id INTEGER PRIMARY KEY, "+", ".join (
                f"{name} {definition}"for name ,definition in tickets_columns .items ()
                )+")"

                await db .execute (create_tickets )
                async with db .execute ("PRAGMA table_info(tickets)")as cursor :
                    existing ={row [1 ]:row [5 ]for row in await cursor .fetchall ()}

                if 'guild_id'not in existing :
                    raise RuntimeError ("the tickets table has no guild_id column; nothing was changed")
                for name ,definition in tickets_columns .items ():
                    if name not in existing :
                        await db .execute (f"ALTER TABLE tickets ADD COLUMN {name} {definition}")
                await db .commit ()
                if not existing ['guild_id']:
                    await self .rebuild_table (db ,"tickets",create_tickets )

                # Left behind when an old migration was interrupted: take back what is missing.
                async with db .execute ("PRAGMA table_info(tickets_backup)")as cursor :
                    backup =[row [1 ]for row in await cursor .fetchall ()]
                if 'guild_id'in backup :
                    shared =', '.join (name for name in backup if name =='guild_id'or name in tickets_columns )
                    try :
                        await db .execute ("BEGIN IMMEDIATE")
                        await db .execute (f"INSERT OR IGNORE INTO tickets ({shared}) SELECT {shared} FROM tickets_backup")
                        await db .execute ("DROP TABLE tickets_backup")
                        await db .commit ()
                    except Exception as e :
                        await db .rollback ()
                        logger .error ("TICKET",f"Could not take back tickets_backup, leaving it in place: {e}")

                await db .execute (
                "UPDATE tickets SET embed_footer = NULL WHERE embed_footer IN ('Powered by AeroX Development', 'Developed By AeroX Development')"
                )

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS ticket_instances (
                        channel_id INTEGER PRIMARY KEY,
                        guild_id INTEGER,
                        creator_id INTEGER,
                        claimer_id INTEGER,
                        closer_id INTEGER,
                        category TEXT DEFAULT 'General',
                        reason TEXT,
                        urgency TEXT DEFAULT 'medium',
                        priority TEXT DEFAULT 'medium',
                        created_at TEXT,
                        claimed_at TEXT,
                        closed_at TEXT,
                        ticket_number INTEGER,
                        status TEXT DEFAULT 'open',
                        is_claimed INTEGER DEFAULT 0
                    )
                """)

                await db .execute (f"""
                    CREATE TABLE IF NOT EXISTS ticket_categories (
                        guild_id INTEGER,
                        category_name TEXT,
                        category_emoji TEXT DEFAULT '{E.VERIFIED}',
                        discord_category_id INTEGER,
                        PRIMARY KEY (guild_id, category_name)
                    )
                """)

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS ticket_support_roles (
                        guild_id INTEGER,
                        role_id INTEGER,
                        PRIMARY KEY (guild_id, role_id)
                    )
                """)

                # rating_message_id ties a rating DM to its ticket; delete_at is when a closed channel goes.
                async with db .execute ("PRAGMA table_info(ticket_instances)")as cursor :
                    existing =[row [1 ]for row in await cursor .fetchall ()]
                for name ,definition in (("rating_message_id","INTEGER"),("delete_at","TEXT")):
                    if name not in existing :
                        await db .execute (f"ALTER TABLE ticket_instances ADD COLUMN {name} {definition}")

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS ticket_counters (
                        guild_id INTEGER PRIMARY KEY,
                        last_number INTEGER
                    )
                """)

                # ticket_id is the ticket number inside one server, so guild_id belongs in the key.
                create_ratings ="""
                    CREATE TABLE IF NOT EXISTS ticket_ratings (
                        ticket_id INTEGER,
                        guild_id INTEGER,
                        user_id INTEGER,
                        rating INTEGER,
                        feedback TEXT,
                        rated_at TEXT,
                        PRIMARY KEY (guild_id, ticket_id, user_id)
                    )
                """
                await db .execute (create_ratings )
                async with db .execute ("PRAGMA table_info(ticket_ratings)")as cursor :
                    keys ={row [1 ]for row in await cursor .fetchall ()if row [5 ]}
                if 'guild_id'not in keys :
                    await self .rebuild_table (db ,"ticket_ratings",create_ratings )

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS ticket_panels (
                        guild_id INTEGER,
                        channel_id INTEGER,
                        message_id INTEGER,
                        panel_type TEXT DEFAULT 'dropdown',
                        created_at TEXT,
                        PRIMARY KEY (guild_id, channel_id)
                    )
                """)

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS ticket_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        guild_id INTEGER,
                        channel_id INTEGER,
                        message_id INTEGER,
                        author_id INTEGER,
                        content TEXT,
                        attachments TEXT,
                        timestamp TEXT
                    )
                """)

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS ticket_cooldowns (
                        user_id INTEGER,
                        guild_id INTEGER,
                        last_ticket TEXT,
                        PRIMARY KEY (user_id, guild_id)
                    )
                """)

                await db .commit ()

        except Exception as e :
            logger .error ("TICKET",f"Failed to setup ticket database: {e}")
            raise

    async def auto_refresh_panels (self ):
        while True :
            try :
                await asyncio .sleep (3600 )
                await self .refresh_expired_panels ()
            except asyncio .CancelledError :
                break
            except Exception as e :
                logger .error ("TICKET",f"Error in panel refresh task: {e}")
                await asyncio .sleep (3600 )

    async def refresh_expired_panels (self ):
        try :
            cutoff =datetime .datetime .utcnow ()-datetime .timedelta (days =3 )

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("""
                    SELECT guild_id, channel_id, message_id, panel_type
                    FROM ticket_panels
                    WHERE datetime(created_at) < datetime(?)
                """,(cutoff .isoformat (),))as cursor :
                    expired_panels =await cursor .fetchall ()

            for guild_id ,channel_id ,message_id ,panel_type in expired_panels :
                guild =self .bot .get_guild (guild_id )
                if guild is None or guild .unavailable :
                    continue

                channel =guild .get_channel (channel_id )
                if channel :
                    # Replaces the old message and its row, or keeps both when sending fails.
                    await self .send_ticket_panel (channel ,panel_type )
                else :
                    async with aiosqlite .connect ("db/tickets.db")as db :
                        await db .execute ("DELETE FROM ticket_panels WHERE channel_id = ?",(channel_id ,))
                        await db .commit ()

        except Exception as e :
            logger .error ("TICKET",f"Error refreshing expired panels: {e}")

    async def check_cooldown (self ,user_id :int ,guild_id :int )->bool :
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :
                # One statement, so two forms sent at the same moment cannot both pass.
                now =datetime .datetime .utcnow ()
                cursor =await db .execute ("""
                    INSERT INTO ticket_cooldowns (user_id, guild_id, last_ticket)
                    VALUES (?, ?, ?)
                    ON CONFLICT (user_id, guild_id) DO UPDATE SET last_ticket = excluded.last_ticket
                    WHERE last_ticket <= ?
                """,(user_id ,guild_id ,now .isoformat (),(now -datetime .timedelta (seconds =60 )).isoformat ()))
                await db .commit ()
                return cursor .rowcount ==1

        except Exception as e :
            logger .error ("TICKET",f"Error checking cooldown: {e}")
            return True

    async def clear_cooldown (self ,user_id :int ,guild_id :int ):
        """Give the cooldown back when no ticket came out of it."""
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :
                await db .execute ("DELETE FROM ticket_cooldowns WHERE user_id = ? AND guild_id = ?",(user_id ,guild_id ))
                await db .commit ()
        except Exception as e :
            logger .error ("TICKET",f"Error clearing cooldown: {e}")

    async def next_ticket_number (self ,guild_id :int )->int :
        """Reserve the next number. The write lock keeps two tickets from sharing one."""
        async with aiosqlite .connect ("db/tickets.db")as db :
            await db .execute ("BEGIN IMMEDIATE")
            await db .execute ("""
                INSERT OR IGNORE INTO ticket_counters (guild_id, last_number)
                SELECT ?, MAX(COUNT(*), COALESCE(MAX(ticket_number), 0)) FROM ticket_instances WHERE guild_id = ?
            """,(guild_id ,guild_id ))
            await db .execute ("UPDATE ticket_counters SET last_number = last_number + 1 WHERE guild_id = ?",(guild_id ,))
            async with db .execute ("SELECT last_number FROM ticket_counters WHERE guild_id = ?",(guild_id ,))as cursor :
                number =(await cursor .fetchone ())[0 ]
            await db .commit ()
        return number

    async def has_open_ticket (self ,user_id :int ,guild_id :int )->bool :
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("""
                    SELECT channel_id FROM ticket_instances
                    WHERE creator_id = ? AND guild_id = ? AND status = 'open'
                """,(user_id ,guild_id ))as cursor :
                    result =await cursor .fetchone ()

                if result :

                    channel =self .bot .get_channel (result [0 ])
                    if channel :
                        return True
                    else :

                        await db .execute ("""
                            UPDATE ticket_instances SET status = 'deleted'
                            WHERE channel_id = ?
                        """,(result [0 ],))
                        await db .commit ()

                return False

        except Exception as e :
            logger .error ("TICKET",f"Error checking open tickets: {e}")
            return False

    def create_branded_embed (self ,title :str ,description :str =None ,color :int =0x000000 )->discord .Embed :
        embed =discord .Embed (title =title ,description =description ,color =color )
        embed .set_author (name =f"{self.bot.user.name} Ticket System",icon_url =self .bot .user .avatar .url if self .bot .user .avatar else None )
        embed .set_footer (text =self .bot .user .name ,icon_url =self .bot .user .avatar .url if self .bot .user .avatar else None )
        embed .timestamp =discord .utils .utcnow ()
        return embed

    async def log_ticket_event (self ,guild_id :int ,event_type :str ,data :Dict [str ,Any ]):
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("SELECT log_channel_id FROM tickets WHERE guild_id = ?",(guild_id ,))as cursor :
                    result =await cursor .fetchone ()

                if not result or not result [0 ]:
                    return

                log_channel =self .bot .get_channel (result [0 ])
                if not log_channel :
                    return

            guild =self .bot .get_guild (guild_id )
            if not guild :
                return

            if event_type =="Created":
                creator =guild .get_member (data ['creator_id'])or await self .bot .fetch_user (data ['creator_id'])
                if not creator :
                    return

                timestamp =int (discord .utils .utcnow ().timestamp ())

                embed =discord .Embed (
                title ="Ticket Created",
                description =(
                "╭━━━━━━━━━━━━━━━━━━━━╮\n"
                "┃ 🆕 Created\n"
                f"┃ 👤 User: {creator.display_name}\n"
                f"┃ 🆔 ID: {creator.id}\n"
                f"┃ 🕒 Time: <t:{timestamp}:F>\n"
                "╰━━━━━━━━━━━━━━━━━━━━╯"
                ),
                color =0x57F287
                )

                embed .set_author (
                name =creator .display_name ,
                icon_url =creator .display_avatar .url
                )
                embed .set_thumbnail (url =creator .display_avatar .url )
                embed .set_footer (
                text =f"Thanks for using {self.bot.user.name} ❤️",
                icon_url =self .bot .user .avatar .url if self .bot .user .avatar else None
                )
                embed .timestamp =discord .utils .utcnow ()

            elif event_type =="Claimed":
                claimer =guild .get_member (data ['claimer_id'])or await self .bot .fetch_user (data ['claimer_id'])
                creator =guild .get_member (data .get ('creator_id',0 ))or await self .bot .fetch_user (data .get ('creator_id',0 ))if data .get ('creator_id')else None

                if not claimer :
                    return

                timestamp =int (discord .utils .utcnow ().timestamp ())

                embed =discord .Embed (
                title ="Ticket Claimed",
                description =(
                "╭━━━━━━━━━━━━━━━━━━━━╮\n"
                "┃ 🎯 Claimed\n"
                f"┃ 🧑‍💼 Staff: {claimer.display_name}\n"
                f"┃ 🕒 Time: <t:{timestamp}:F>\n"
                "╰━━━━━━━━━━━━━━━━━━━━╯"
                ),
                color =0x00B0F4
                )

                if creator :
                    embed .set_author (
                    name =creator .display_name ,
                    icon_url =creator .display_avatar .url
                    )

                embed .set_thumbnail (url =claimer .display_avatar .url )
                embed .set_footer (
                text =f"Thanks for using {self.bot.user.name} ❤️",
                icon_url =self .bot .user .avatar .url if self .bot .user .avatar else None
                )
                embed .timestamp =discord .utils .utcnow ()

            elif event_type =="Closed":
                closer =guild .get_member (data ['closer_id'])or await self .bot .fetch_user (data ['closer_id'])
                creator =guild .get_member (data ['creator_id'])or await self .bot .fetch_user (data ['creator_id'])

                if not closer or not creator :
                    return

                timestamp =int (discord .utils .utcnow ().timestamp ())

                embed =discord .Embed (
                title ="Ticket Closed",
                description =(
                "╭━━━━━━━━━━━━━━━━━━━━╮\n"
                "┃ 🔒 Closed\n"
                f"┃ 🧑‍💼 Staff: {closer.display_name}\n"
                f"┃ 🕒 Time: <t:{timestamp}:F> • <t:{timestamp}:R>\n"
                "╰━━━━━━━━━━━━━━━━━━━━╯"
                ),
                color =0xED4245
                )

                embed .set_author (
                name =creator .display_name ,
                icon_url =creator .display_avatar .url
                )
                embed .set_thumbnail (url =self .bot .user .avatar .url if self .bot .user .avatar else None )
                embed .set_footer (
                text =f"Thanks for using {self.bot.user.name} ❤️",
                icon_url =self .bot .user .avatar .url if self .bot .user .avatar else None
                )
                embed .timestamp =discord .utils .utcnow ()

                layout =V2 .from_view (embed ,TicketAuthorInfoView (data ['creator_id']))
                if data .get ('transcript'):
                    filename =f"ticket-{data.get('ticket_number', 'unknown')}-transcript.html"
                    await log_channel .send (
                    file =discord .File (io .StringIO (data ['transcript']),filename =filename ),
                    view =_attach_file (layout ,filename )
                    )
                else :
                    await log_channel .send (view =layout )
                return

            elif event_type =="Rated":
                user =guild .get_member (data ['user_id'])or await self .bot .fetch_user (data ['user_id'])
                if not user :
                    return

                rating =data ['rating']
                stars ="⭐"*rating

                color =0xFFD700 if rating >=4 else 0x00B0F4 if rating >=3 else 0xFF6B35 if rating >=2 else 0xED4245

                reaction_emoji ="🥰"if rating ==5 else "😊"if rating ==4 else "😐"if rating ==3 else "😞"if rating ==2 else "😢"

                embed =discord .Embed (
                title ="💝 Customer Feedback Received",
                description =(
                f"╭━━━━━━━━━━━━━━━━━━━━╮\n"
                f"┃ {reaction_emoji} Customer Rating\n"
                f"┃ 🎫 Ticket: #{data.get('ticket_number', 'Unknown')}\n"
                f"┃ ⭐ Rating: {stars} ({rating}/5)\n"
                f"┃ 👤 User: {user.display_name}\n"
                f"╰━━━━━━━━━━━━━━━━━━━━╯"
                ),
                color =color
                )

                embed .set_author (
                name =user .display_name ,
                icon_url =user .display_avatar .url
                )
                embed .set_thumbnail (url =user .display_avatar .url )

                if data .get ('feedback')and data ['feedback'].strip ():
                    feedback_text =data ['feedback'][:200 ]+"..."if len (data ['feedback'])>200 else data ['feedback']
                    embed .add_field (
                    name ="💬 Additional Feedback",
                    value =f"```\n{feedback_text}\n```",
                    inline =False
                    )

                embed .set_footer (
                text =f"Thanks for using {self.bot.user.name} ❤️",
                icon_url =self .bot .user .avatar .url if self .bot .user .avatar else None
                )
                embed .timestamp =discord .utils .utcnow ()

            await log_channel.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error ("TICKET",f"Error logging ticket event: {e}")

    async def _failed (self ,ctx :commands .Context ,action :str ,error :Exception ):
        logger .error ("TICKET",f"Error {action}: {error}")
        text =f"{E.ERROR} Something went wrong while {action}."
        if isinstance (error ,discord .Forbidden ):
            text +=" I'm missing a permission I need for this."
        elif isinstance (error ,RuntimeError ):
            text +=f" {error}"
        try :
            await ctx .send (view =V2 .simple (text ))
        except discord .HTTPException :
            pass

    @commands .hybrid_group (invoke_without_command =True ,name ="ticket",description ="🎫 Ticket system commands")
    async def ticket (self ,ctx :commands .Context ):
        if ctx .subcommand_passed is None :
            await ctx .send_help (ctx .command )

    @ticket .command (name ="setup",description ="🎮 Setup the ticket system with interactive dropdowns")
    @commands .has_permissions (manage_guild =True )
    async def setup (self ,ctx :commands .Context ):
        try :

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("SELECT * FROM tickets WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    existing =await cursor .fetchone ()

            if existing :
                embed =discord .Embed (
                title =f"{E.WARN} Ticket System Already Configured",
                description =f"A ticket system is already set up for {ctx.guild.name}. Use `ticket reset` to reset it or other commands to modify it.",
                color =0x000000
                )
                await ctx.send(view=V2.embed_to_v2(embed))
                return

            view =TicketSetupView (ctx .author ,ctx .guild ,self )
            message =await ctx.send(view=view )
            view .message =message

        except Exception as e :
            await self ._failed (ctx ,"setting up tickets",e )

    @ticket .command (name ="reset",description ="⚠️ Reset the entire ticket system")
    @commands .has_permissions (manage_guild =True )
    async def reset (self ,ctx :commands .Context ):
        try :

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("SELECT * FROM tickets WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    existing =await cursor .fetchone ()

            if not existing :
                embed =self .create_branded_embed (
                f"{E.WARN} No Ticket System Found",
                f"No ticket system is configured for {ctx.guild.name}. Use `ticket setup` to create one."
                )
                await ctx.send(view=V2.embed_to_v2(embed))
                return

            view =TicketResetConfirmView (ctx .author ,self ,ctx .guild )
            embed =self .create_branded_embed (
            f"{E.WARN} Confirm Ticket System Reset",
            f"**This will completely reset the ticket system for {ctx.guild.name}!**\n\n"
            f"**What will be deleted:**\n"
            f"• All ticket configuration\n"
            f"• All ticket categories and their Discord categories\n"
            f"• All active ticket channels\n"
            f"• All ticket history and ratings\n"
            f"• All support role configurations\n\n"
            f"**{E.WARN} This action cannot be undone!**\n\n"
            f"Click **Confirm Reset** to proceed or **Cancel** to abort."
            )
            embed .color =0x000000

            await ctx.send(view=V2.from_view(embed, view))

        except Exception as e :
            await self ._failed (ctx ,"resetting tickets",e )

    @ticket .command (name ="close",description ="Close the current ticket")
    async def close (self ,ctx :commands .Context ):
        if not await is_ticket_channel (self .bot ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} This command can only be used in ticket channels."))
            return

        if not await self .can_manage_ticket (ctx .author ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} You don't have permission to close this ticket."))
            return

        if await self .is_closed (ctx .channel .id ):
            await ctx .send (view=V2.simple(CLOSED_TICKET))
            return

        await ctx.send(view=TicketCloseConfirmView(ctx.author, self))

    @ticket .command (name ="transcript",description ="📄 Get ticket transcript")
    async def transcript (self ,ctx :commands .Context ):
        if not await is_ticket_channel (self .bot ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} This command can only be used in ticket channels."))
            return

        if not await self .can_manage_ticket (ctx .author ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} You don't have permission to view this ticket's transcript."))
            return

        try :
            await ctx .defer ()
            transcript =await self .generate_transcript (ctx .channel )

            ticket_info =await self .get_ticket_info (ctx .channel .id )
            filename =f"ticket-{ticket_info['ticket_number'] if ticket_info else 'unknown'}-transcript.html"

            transcript_file =discord .File (
            io .StringIO (transcript ),
            filename =filename
            )

            embed =self .create_branded_embed (
            "📄 Ticket Transcript",
            f"Transcript for {ctx.channel.mention}"
            )

            await ctx.send(file=transcript_file, view=_attach_file(V2.embed_to_v2(embed), filename))

        except Exception as e :
            await self ._failed (ctx ,"generating the transcript",e )

    @ticket .command (name ="add",description ="➕ Add user to ticket")
    async def add (self ,ctx :commands .Context ,user :discord .Member ):
        if not await is_ticket_channel (self .bot ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} This command can only be used in ticket channels."))
            return

        if not await self .can_manage_ticket (ctx .author ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} You don't have permission to add users to this ticket."))
            return

        try :
            await ctx .channel .set_permissions (
            user ,
            view_channel =True ,
            send_messages =True ,
            read_message_history =True
            )

            embed =self .create_branded_embed (
            "➕ User Added",
            f"{user.mention} has been added to this ticket"
            )

            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            await self ._failed (ctx ,"adding that user",e )

    @ticket .command (name ="remove",description ="➖ Remove user from ticket")
    async def remove (self ,ctx :commands .Context ,user :discord .Member ):
        if not await is_ticket_channel (self .bot ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} This command can only be used in ticket channels."))
            return

        if not await self .can_manage_ticket (ctx .author ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} You don't have permission to remove users from this ticket."))
            return

        try :
            await ctx .channel .set_permissions (user ,overwrite =None )

            embed =self .create_branded_embed (
            "➖ User Removed",
            f"{user.mention} has been removed from this ticket"
            )

            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            await self ._failed (ctx ,"removing that user",e )

    @ticket .command (name ="rename",description ="✏️ Rename the ticket channel")
    async def rename (self ,ctx :commands .Context ,*,new_name :str ):
        if not await is_ticket_channel (self .bot ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} This command can only be used in ticket channels."))
            return

        if not await self .can_manage_ticket (ctx .author ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} You don't have permission to rename this ticket."))
            return

        try :
            old_name =ctx .channel .name
            await ctx .defer ()
            await _rename_channel (ctx .channel ,new_name )

            embed =self .create_branded_embed (
            "✏️ Ticket Renamed",
            f"**Old name:** {old_name}\n**New name:** {new_name}"
            )

            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            await self ._failed (ctx ,"renaming the ticket",e )

    @ticket .command (name ="claim",description ="🤝 Claim the current ticket")
    async def claim (self ,ctx :commands .Context ):
        if not await is_ticket_channel (self .bot ,ctx .channel ):
            await ctx .send (view=V2.simple(f"{E.ERROR} This command can only be used in ticket channels."))
            return

        if not await user_has_support_role (self .bot ,ctx .author ):
            await ctx .send (view=V2.simple(f"{E.ERROR} You don't have permission to claim tickets."))
            return

        try :

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("""
                    SELECT is_claimed, claimer_id, creator_id FROM ticket_instances
                    WHERE channel_id = ?
                """,(ctx .channel .id ,))as cursor :
                    result =await cursor .fetchone ()

                if not result :
                    await ctx .send (view=V2.simple(f"{E.ERROR} Could not find ticket information."))
                    return

                is_claimed ,claimer_id ,creator_id =result

                if is_claimed and claimer_id :
                    claimer =ctx .guild .get_member (claimer_id )
                    claimer_name =claimer .mention if claimer else f"<@{claimer_id}>"
                    await ctx .send (view=V2.simple(f"{E.ERROR} This ticket is already claimed by {claimer_name}."))
                    return

                if not await self .take_claim (db ,ctx .channel .id ,ctx .author .id ):
                    await ctx .send (view=V2.simple(f"{E.ERROR} This ticket was just claimed by someone else, or it is closed."))
                    return

            embed =self .create_branded_embed (
            "🤝 Ticket Claimed",
            f"This ticket has been claimed by {ctx.author.mention}"
            )

            await self .log_ticket_event (ctx .guild .id ,"Claimed",{
            'channel_id':ctx .channel .id ,
            'claimer_id':ctx .author .id ,
            'creator_id':creator_id
            })

            await ctx.send(view=V2.embed_to_v2(embed))
            await self .refresh_ticket_card (ctx .channel )

        except Exception as e :
            await self ._failed (ctx ,"claiming the ticket",e )

    async def get_category_channel (self ,guild :discord .Guild ,name :str ):
        """The Discord category of a configured ticket category, if both still exist."""
        async with aiosqlite .connect ("db/tickets.db")as db :
            async with db .execute (
            "SELECT discord_category_id FROM ticket_categories WHERE guild_id = ? AND category_name = ?",
            (guild .id ,name )
            )as cursor :
                row =await cursor .fetchone ()
        return guild .get_channel (row [0 ])if row and row [0 ]else None

    @ticket .command (name ="category-add",description ="📂 Add a ticket category")
    @commands .has_permissions (manage_guild =True )
    async def category_add (self ,ctx :commands .Context ,emoji :str ,*,name :str ):
        if len (name )>98 :
            await ctx .send (view=V2.simple(f"{E.ERROR} Category names can be at most 98 characters long."))
            return

        try :
            await ctx .defer ()

            # Adding a name again updates it; it must not leave a second Discord category behind.
            category_channel =await self .get_category_channel (ctx .guild ,name )
            already_exists =category_channel is not None
            if not already_exists :
                category_channel =await ctx .guild .create_category (
                name =f"🎫 {name}",
                reason =f"Category created for ticket type: {name}"
                )

            overwrites ={
            ctx .guild .default_role :discord .PermissionOverwrite (view_channel =False ),
            ctx .guild .me :discord .PermissionOverwrite (
            view_channel =True ,
            manage_channels =True ,
            manage_permissions =True
            )
            }

            async with aiosqlite .connect ("db/tickets.db")as db :

                async with db .execute ("SELECT role_id FROM tickets WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    result =await cursor .fetchone ()
                    if result :
                        main_role =ctx .guild .get_role (result [0 ])
                        if main_role :
                            overwrites [main_role ]=discord .PermissionOverwrite (
                            view_channel =True ,
                            manage_channels =True ,
                            manage_permissions =True
                            )

                async with db .execute ("SELECT role_id FROM ticket_support_roles WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    support_roles =await cursor .fetchall ()
                    for role_id ,in support_roles :
                        role =ctx .guild .get_role (role_id )
                        if role :
                            overwrites [role ]=discord .PermissionOverwrite (
                            view_channel =True ,
                            manage_channels =True ,
                            manage_permissions =True
                            )

            await category_channel .edit (overwrites =overwrites )

            async with aiosqlite .connect ("db/tickets.db")as db :
                await db .execute ("""
                    INSERT OR REPLACE INTO ticket_categories (guild_id, category_name, category_emoji, discord_category_id)
                    VALUES (?, ?, ?, ?)
                """,(ctx .guild .id ,name ,emoji ,category_channel .id ))
                await db .commit ()

            embed =self .create_branded_embed (
            f"{E.VERIFIED} Category Added",
            f"{emoji} **{name}** has been added to ticket categories\n"
            f"Discord category {'kept' if already_exists else 'created'}: {category_channel.mention}"
            )
            await ctx.send(view=V2.embed_to_v2(embed))

            await self .refresh_all_panels (ctx .guild )

        except Exception as e :
            await self ._failed (ctx ,"adding the category",e )

    @ticket .command (name ="category-remove",description ="🗑️ Remove a ticket category")
    @commands .has_permissions (manage_guild =True )
    async def category_remove (self ,ctx :commands .Context ,*,name :str ):
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :

                async with db .execute ("""
                    SELECT discord_category_id FROM ticket_categories
                    WHERE guild_id = ? AND category_name = ?
                """,(ctx .guild .id ,name ))as cursor :
                    result =await cursor .fetchone ()

                if not result :
                    await ctx .send (view=V2.simple(f"{E.WARN} Category **{name}** not found."))
                    return

                if result [0 ]:
                    category_channel =ctx .guild .get_channel (result [0 ])
                    if category_channel :
                        await category_channel .delete (reason =f"Ticket category '{name}' removed")

                await db .execute ("""
                    DELETE FROM ticket_categories
                    WHERE guild_id = ? AND category_name = ?
                """,(ctx .guild .id ,name ))
                await db .commit ()

            embed =self .create_branded_embed (
            f"{E.VERIFIED} Category Removed",
            f"**{name}** has been removed from ticket categories and its Discord category has been deleted"
            )
            await ctx.send(view=V2.embed_to_v2(embed))

            await self .refresh_all_panels (ctx .guild )

        except Exception as e :
            await self ._failed (ctx ,"removing the category",e )

    @ticket .command (name ="category-list",description ="📋 List all ticket categories")
    async def category_list (self ,ctx :commands .Context ):
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("""
                    SELECT category_name, category_emoji, discord_category_id FROM ticket_categories
                    WHERE guild_id = ? ORDER BY category_name
                """,(ctx .guild .id ,))as cursor :
                    categories =await cursor .fetchall ()

            embed =self .create_branded_embed ("📂 Ticket Categories")

            if categories :
                category_list =[]
                for name ,emoji ,discord_id in categories :
                    category_channel =ctx .guild .get_channel (discord_id )if discord_id else None
                    status =E.VERIFIED if category_channel else E.ERROR
                    category_list .append (f"{emoji} **{name}** {status}")

                embed .description ="\n".join (category_list )
                embed .add_field (
                name ="Legend",
                value =f"{E.VERIFIED} = Discord category exists\n{E.ERROR} = Discord category missing",
                inline =False
                )
            else :
                embed .description ="No categories configured. Use `ticket category-add` to add some!"

            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            await self ._failed (ctx ,"listing the categories",e )

    @ticket .command (name ="category-default",description ="📦 Add default ticket categories")
    @commands .has_permissions (manage_guild =True )
    async def category_default (self ,ctx :commands .Context ):
        default_categories =[
        (E.TEXT,"Technical Support"),
        (E.TICKET,"Billing & Payments"),
        ("🎫","General Questions"),
        (E.WARN,"Report Issue"),
        (E.STAR,"Feature Request"),
        (E.DIAMOND,"Partnership Inquiry")
        ]

        try :
            await ctx .defer ()
            added_categories =[]
            kept_categories =[]
            for emoji ,name in default_categories :
                try :
                    if await self .get_category_channel (ctx .guild ,name ):
                        kept_categories .append (f"{emoji} **{name}**")
                        continue

                    category_channel =await ctx .guild .create_category (
                    name =f"🎫 {name}",
                    reason =f"Default category created for ticket type: {name}"
                    )

                    overwrites ={
                    ctx .guild .default_role :discord .PermissionOverwrite (view_channel =False ),
                    ctx .guild .me :discord .PermissionOverwrite (
                    view_channel =True ,
                    manage_channels =True ,
                    manage_permissions =True
                    )
                    }
                    await category_channel .edit (overwrites =overwrites )

                    async with aiosqlite .connect ("db/tickets.db")as db :
                        await db .execute ("""
                            INSERT OR REPLACE INTO ticket_categories (guild_id, category_name, category_emoji, discord_category_id)
                            VALUES (?, ?, ?, ?)
                        """,(ctx .guild .id ,name ,emoji ,category_channel .id ))
                        await db .commit ()

                    added_categories .append (f"{emoji} **{name}**")

                except Exception as e :
                    logger .error ("TICKET",f"Error creating category {name}: {e}")
                    continue

            lines =[]
            if added_categories :
                lines +=["The following default categories have been added:\n",*added_categories ]
            if kept_categories :
                lines +=["\nAlready there:\n"if lines else "These default categories already exist:\n",*kept_categories ]

            failed =len (default_categories )-len (added_categories )-len (kept_categories )
            if failed :
                lines .append (f"\n{E.WARN} {failed} could not be created. Check that I can manage channels.")

            embed =self .create_branded_embed (
            f"{E.VERIFIED} Default Categories Added"if added_categories else "📂 Default Categories",
            "\n".join (lines )
            )
            await ctx.send(view=V2.embed_to_v2(embed))

            if added_categories :
                await self .refresh_all_panels (ctx .guild )

        except Exception as e :
            await self ._failed (ctx ,"adding the default categories",e )

    @ticket .command (name ="panel-send",description ="📋 Send the ticket panel")
    @app_commands .describe (panel_type ="Choose between dropdown menu or button style")
    @app_commands .choices (panel_type =[
    app_commands .Choice (name ="Dropdown Menu",value ="dropdown"),
    app_commands .Choice (name ="Buttons",value ="buttons")
    ])
    @commands .has_permissions (manage_guild =True )
    async def panel_send (self ,ctx :commands .Context ,panel_type :str ="dropdown"):
        try :

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("SELECT * FROM tickets WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    config =await cursor .fetchone ()

                if not config :
                    await ctx .send (view=V2.simple(f"{E.ERROR} Ticket system not setup. Use `ticket setup` first."))
                    return

            await ctx .defer ()
            panel_type ="buttons"if panel_type .lower ().startswith ("button")else "dropdown"
            panel_message =await self .send_ticket_panel (ctx .channel ,panel_type )

            if panel_message :
                embed =self .create_branded_embed (
                f"{E.VERIFIED} Panel Sent",
                f"Ticket panel ({panel_type}) has been sent successfully!"
                )
                await ctx.send(view=V2.embed_to_v2(embed))
            else :
                await ctx .send (view=V2.simple(
                f"{E.ERROR} Discord did not accept the panel. Check that I can write in this channel and that "
                "the image links in `ticket panel-edit` are valid."
                ))

        except Exception as e :
            await self ._failed (ctx ,"sending the panel",e )

    @ticket .command (name ="panel-edit",description ="🎨 Customize the ticket panel appearance")
    @commands .has_permissions (manage_guild =True )
    async def panel_edit (self ,ctx :commands .Context ):
        try :

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute (
                "SELECT embed_title, embed_description, embed_image, embed_thumbnail, embed_color FROM tickets WHERE guild_id = ?",
                (ctx .guild .id ,)
                )as cursor :
                    config =await cursor .fetchone ()

            if not config :
                await ctx .send (view=V2.simple(f"{E.ERROR} Ticket system not setup. Use `ticket setup` first."))
                return

            await ctx .send (view =PanelEditView (ctx .author ,config ))

        except Exception as e :
            await self ._failed (ctx ,"opening the panel editor",e )

    @ticket .command (name ="log-channel",description ="📋 Set the channel where ticket transcripts are logged")
    @commands .has_permissions (manage_guild =True )
    async def log_channel (self ,ctx :commands .Context ,channel :discord .TextChannel =None ):
        try :

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("SELECT 1 FROM tickets WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    config =await cursor .fetchone ()

                if not config :
                    await ctx .send (view=V2.simple(f"{E.ERROR} Ticket system not setup. Use `ticket setup` first."))
                    return

                await db .execute (
                "UPDATE tickets SET log_channel_id = ? WHERE guild_id = ?",
                (channel .id if channel else None ,ctx .guild .id )
                )
                await db .commit ()

            if channel :
                await ctx .send (view=V2.simple (
                f"Ticket transcripts will now be logged to {channel.mention}.",
                title =f"{E.CLIPBOARD} Log Channel Set"
                ))
            else :
                await ctx .send (view=V2.simple (
                "Transcript logging is now disabled — no log channel is set.",
                title =f"{E.CHECK} Log Channel Cleared"
                ))

        except Exception as e :
            await self ._failed (ctx ,"setting the log channel",e )

    async def can_manage_ticket (self ,user :discord .Member ,channel :discord .TextChannel )->bool :
        try :

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("""
                    SELECT creator_id FROM ticket_instances WHERE channel_id = ?
                """,(channel .id ,))as cursor :
                    result =await cursor .fetchone ()

                if result and result [0 ]==user .id :
                    return True

            return await user_has_support_role (self .bot ,user )

        except Exception as e :
            logger .error ("TICKET",f"Error checking ticket permissions: {e}")
            return False

    async def refresh_ticket_card(self, channel):
        """Re-render the pinned ticket card so it matches the database."""
        try:
            info = await self.get_ticket_info(channel.id)
            if not info:
                return
            card = build_ticket_card(channel.guild, info)
            for message in await channel.pins():
                # Only the card has components; the role ping is also pinned.
                if message.author.id == self.bot.user.id and message.components:
                    await message.edit(view=card)
                    return

            # No card found (e.g. it was unpinned) - post a fresh one.
            message = await channel.send(view=card)
            try:
                await message.pin()
            except discord.HTTPException:
                pass
        except Exception as e:
            logger.error("TICKET", f"Error refreshing ticket card: {e}")

    async def is_closed(self, channel_id: int) -> bool:
        info = await self.get_ticket_info(channel_id)
        return bool(info) and info['status'] == 'closed'

    async def take_claim(self, db, channel_id: int, user_id: int) -> bool:
        """Claim an unclaimed, open ticket. False when somebody else was faster."""
        cursor = await db.execute(
            """
            UPDATE ticket_instances
            SET claimer_id = ?, claimed_at = ?, is_claimed = 1
            WHERE channel_id = ? AND status != 'closed'
            AND (claimer_id IS NULL OR COALESCE(is_claimed, 0) = 0)
            """,
            (user_id, datetime.datetime.utcnow().isoformat(), channel_id),
        )
        await db.commit()
        return cursor.rowcount == 1

    async def claim_ticket_for(self, interaction: discord.Interaction):
        """Shared claim logic for the card button and the staff panel button."""
        try:
            async with aiosqlite.connect("db/tickets.db") as db:
                async with db.execute(
                    "SELECT is_claimed, claimer_id, creator_id FROM ticket_instances WHERE channel_id = ?",
                    (interaction.channel.id,),
                ) as cursor:
                    result = await cursor.fetchone()

                if not result:
                    return False, f"{E.ERROR} Could not find ticket information."

                is_claimed, claimer_id, creator_id = result

                if is_claimed and claimer_id:
                    claimer = interaction.guild.get_member(claimer_id)
                    name = claimer.mention if claimer else f"<@{claimer_id}>"
                    return False, f"{E.ERROR} This ticket is already claimed by {name}."

                if not await self.take_claim(db, interaction.channel.id, interaction.user.id):
                    return False, f"{E.ERROR} This ticket was just claimed by someone else, or it is closed."

            await self.log_ticket_event(interaction.guild.id, "Claimed", {
                'channel_id': interaction.channel.id,
                'claimer_id': interaction.user.id,
                'creator_id': creator_id,
            })
            await self.refresh_ticket_card(interaction.channel)
            return True, f"{E.CLAIM} This ticket is now claimed by {interaction.user.mention}."

        except Exception as e:
            logger.error("TICKET", f"Error claiming ticket: {e}")
            return False, f"{E.ERROR} Something went wrong while claiming this ticket."


    async def get_ticket_info (self ,channel_id :int )->Optional [Dict [str ,Any ]]:
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("""
                    SELECT * FROM ticket_instances WHERE channel_id = ?
                """,(channel_id ,))as cursor :
                    result =await cursor .fetchone ()

                if result :
                    columns =[desc [0 ]for desc in cursor .description ]
                    return dict (zip (columns ,result ))

                return None

        except Exception as e :
            logger .error ("TICKET",f"Error getting ticket info: {e}")
            return None

    async def generate_transcript (self ,channel :discord .TextChannel )->str :
        from utils .transcript import generate_transcript

        ticket_info =await self .get_ticket_info (channel .id )

        return await generate_transcript (self .bot ,channel ,ticket_info )

    def format_duration (self ,duration :datetime .timedelta )->str :
        total_seconds =int (duration .total_seconds ())
        days =total_seconds //86400
        hours =(total_seconds %86400 )//3600
        minutes =(total_seconds %3600 )//60

        parts =[]
        if days :
            parts .append (f"{days}d")
        if hours :
            parts .append (f"{hours}h")
        if minutes :
            parts .append (f"{minutes}m")

        return " ".join (parts )if parts else "< 1m"

    async def send_rating_dm (self ,user_id :int ,ticket_info :Dict [str ,Any ],transcript :Optional [str ]):
        try :
            user =self .bot .get_user (user_id )
            if not user :
                logger .warn ("TICKET",f"Could not find user {user_id} for rating DM")
                return

            if not ticket_info :
                logger .error ("TICKET","No ticket info provided for rating DM")
                return

            ticket_number =ticket_info .get ('ticket_number','Unknown')
            guild_id =ticket_info .get ('guild_id')

            guild =self .bot .get_guild (guild_id )if guild_id else None

            embed =discord .Embed (
            title ="Ticket Closed",
            description =f"Hey {user.display_name}! 👋\nYour ticket (#{ticket_number}) has just been closed by a staff member.\n\nThank you for reaching out to us. If you need further help, feel free to open a new ticket anytime!",
            color =0x000000
            )

            embed .set_author (
            name =self .bot .user .display_name ,
            icon_url =self .bot .user .avatar .url if self .bot .user .avatar else None
            )

            if guild and guild .icon :
                embed .set_thumbnail (url =guild .icon .url )

            embed .set_footer (text =f"Thanks for using {self.bot.user.name} ❤️")

            try :

                rating_message =await user.send(view=V2.embed_to_v2(embed))

                rating_embed =discord .Embed (
                title ="⭐ How was our support?",
                description ="We'd love to hear your feedback. Please rate your experience below!",
                color =0xFEE75C
                )
                rating_embed .set_footer (text ="Your feedback helps us improve.")

                select_message =await user.send(view=V2.from_view(rating_embed, RatingSelectOnlyView(ticket_info, rating_message)))

                # Remembered so the rating still belongs to this ticket after a restart.
                async with aiosqlite .connect ("db/tickets.db")as db :
                    await db .execute (
                    "UPDATE ticket_instances SET rating_message_id = ? WHERE channel_id = ?",
                    (select_message .id ,ticket_info ['channel_id'])
                    )
                    await db .commit ()

                if transcript :
                    await user .send (file =discord .File (
                    io .StringIO (transcript ),
                    filename =f"ticket-{ticket_number}-transcript.html"
                    ))

                logger .info ("TICKET",f"Sent rating DM and transcript to user {user_id} for ticket #{ticket_number}")

            except discord .Forbidden :
                logger .warn ("TICKET",f"Could not send DM to user {user_id} - DMs disabled")

            except discord .HTTPException as e :
                logger .error ("TICKET",f"HTTP error sending DM to user {user_id}: {e}")

        except Exception as e :
            logger .error ("TICKET",f"Error sending rating DM to user {user_id}: {e}")
            import traceback
            logger .error ("TICKET",f"Full traceback: {traceback.format_exc()}")

    async def create_ticket_channel (self ,interaction :discord .Interaction ,category :str ,reason :str ):
        user_id ,guild_id =interaction .user .id ,interaction .guild .id
        ticket_channel =None
        recorded =False
        try :
            await interaction .response .defer (ephemeral =True )

            if await self .has_open_ticket (user_id ,guild_id ):
                await interaction .followup .send (
                view=V2.simple(f"{E.ERROR} You already have an open ticket! Please close it before creating a new one."),
                ephemeral =True
                )
                return

            if not await self .check_cooldown (user_id ,guild_id ):
                await interaction .followup .send (
                view=V2.simple("⏰ You're on cooldown! Please wait before creating another ticket."),
                ephemeral =True
                )
                return

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("""
                    SELECT role_id, ping_role_id, category_id FROM tickets WHERE guild_id = ?
                """,(interaction .guild .id ,))as cursor :
                    config =await cursor .fetchone ()

                if not config :
                    await self .clear_cooldown (user_id ,guild_id )
                    await interaction .followup .send (view=V2.simple(f"{E.ERROR} Ticket system not configured."),ephemeral =True )
                    return

                async with db .execute ("""
                    SELECT discord_category_id FROM ticket_categories
                    WHERE guild_id = ? AND category_name = ?
                """,(interaction .guild .id ,category ))as cursor :
                    category_result =await cursor .fetchone ()

                category_id =category_result [0 ]if category_result and category_result [0 ]else config [2 ]

                if not category_id :
                    await self .clear_cooldown (user_id ,guild_id )
                    await interaction .followup .send (view=V2.simple(f"{E.ERROR} No category channel configured."),ephemeral =True )
                    return

            category_channel =interaction .guild .get_channel (category_id )
            support_role =interaction .guild .get_role (config [0 ])
            ping_role =interaction .guild .get_role (config [1 ])if config [1 ]else None

            if not category_channel or not support_role :
                await self .clear_cooldown (user_id ,guild_id )
                await interaction .followup .send (view=V2.simple(f"{E.ERROR} Ticket system configuration is invalid."),ephemeral =True )
                return

            all_support_roles =await get_all_support_roles (self .bot ,interaction .guild .id )

            overwrites ={
            interaction .guild .default_role :discord .PermissionOverwrite (view_channel =False ),
            interaction .user :discord .PermissionOverwrite (
            view_channel =True ,
            send_messages =True ,
            read_message_history =True
            ),
            support_role :discord .PermissionOverwrite (
            view_channel =True ,
            send_messages =True ,
            read_message_history =True ,
            manage_messages =True
            ),
            interaction .guild .me :discord .PermissionOverwrite (
            view_channel =True ,
            send_messages =True ,
            manage_channels =True ,
            manage_messages =True
            )
            }

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("SELECT role_id FROM ticket_support_roles WHERE guild_id = ?",(interaction .guild .id ,))as cursor :
                    support_roles =await cursor .fetchall ()
                    for role_id ,in support_roles :
                        role =interaction .guild .get_role (role_id )
                        if role and role .id !=support_role .id :
                            overwrites [role ]=discord .PermissionOverwrite (
                            view_channel =True ,
                            send_messages =True ,
                            read_message_history =True ,
                            manage_messages =True
                            )

            ticket_number =await self .next_ticket_number (guild_id )
            channel_name =f"ticket-{interaction.user.name}-{ticket_number}"
            ticket_channel =await interaction .guild .create_text_channel (
            name =channel_name ,
            category =category_channel ,
            overwrites =overwrites ,
            topic =f"Ticket #{ticket_number} | {category} | Created by {interaction.user}"
            )

            async with aiosqlite .connect ("db/tickets.db")as db :
                await db .execute ("""
                    INSERT INTO ticket_instances
                    (channel_id, guild_id, creator_id, category, reason, created_at, ticket_number, status, is_claimed)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'open', 0)
                """,(
                ticket_channel .id ,
                interaction .guild .id ,
                interaction .user .id ,
                category ,
                reason ,
                datetime .datetime .utcnow ().isoformat (),
                ticket_number
                ))
                await db .commit ()
            recorded =True

            ping_messages =[]

            for role in all_support_roles :
                if role :
                    ping_messages .append (role .mention )

            if ping_role :
                ping_messages .append (ping_role .mention )

            if ping_messages :
                ping_message =" ".join (ping_messages )
                await ticket_channel .send (ping_message , allowed_mentions =discord .AllowedMentions (everyone =False ,users =True ,roles =True ,replied_user =False ))

            created_time =datetime .datetime .utcnow ()
            ticket_info ={
            'ticket_number':ticket_number ,
            'creator_id':interaction .user .id ,
            'claimer_id':None ,
            'created_at':created_time .isoformat (),
            'category':category ,
            'reason':reason ,
            'priority':'medium' ,
            'status':'open'
            }
            welcome_message =await ticket_channel .send (view =build_ticket_card (interaction .guild ,ticket_info ))

            try :
                await welcome_message .pin ()
            except discord .HTTPException :
                pass

            await self .log_ticket_event (interaction .guild .id ,"Created",{
            'channel_id':ticket_channel .id ,
            'creator_id':interaction .user .id ,
            'category':category ,
            'reason':reason ,
            'priority':'medium',
            'ticket_number':ticket_number
            })

            embed =self .create_branded_embed (
            f"{E.VERIFIED} Ticket Created",
            f"Your ticket has been created: {ticket_channel.mention}"
            )
            await interaction.followup.send(ephemeral=True, view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error ("TICKET",f"Error creating ticket: {e}")

            if recorded :
                text =f"{E.WARN} Your ticket has been created: {ticket_channel.mention}, but part of its setup failed."
            else :
                text =f"{E.ERROR} Your ticket could not be created. Please tell a staff member."
                await self .clear_cooldown (user_id ,guild_id )
                if ticket_channel :
                    try :
                        await ticket_channel .delete (reason ="Ticket could not be saved")
                    except discord .HTTPException :
                        pass
            try :
                await interaction .followup .send (view=V2.simple(text ),ephemeral =True )
            except discord .HTTPException :
                pass

    async def refresh_all_panels (self ,guild :discord .Guild ):
        try :
            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("""
                    SELECT channel_id, message_id, panel_type FROM ticket_panels
                    WHERE guild_id = ?
                """,(guild .id ,))as cursor :
                    panels =await cursor .fetchall ()

            refreshed_count =0
            for channel_id ,message_id ,panel_type in panels :
                try :
                    channel =guild .get_channel (channel_id )
                    if not channel :
                        logger .warn ("TICKET",f"Channel {channel_id} not found, skipping panel refresh")
                        continue

                    new_message =await self .send_ticket_panel (channel ,panel_type )
                    if new_message :
                        refreshed_count +=1
                        logger .info ("TICKET",f"Refreshed panel in {channel.name} for guild {guild.name}")
                    else :
                        logger .error ("TICKET",f"Failed to send new panel in {channel.name}")

                except Exception as e :
                    logger .error ("TICKET",f"Error refreshing panel {message_id} in channel {channel_id}: {e}")

            logger .info ("TICKET",f"Successfully refreshed {refreshed_count}/{len(panels)} panels for guild {guild.name}")
            return refreshed_count ,len (panels )

        except Exception as e :
            logger .error ("TICKET",f"Error refreshing all panels for guild {guild.id}: {e}")
            return 0 ,0

    async def send_ticket_panel (self ,channel :discord .TextChannel ,panel_type :str ):
        """Post the panel in a channel. The channel's old panel is deleted only once the new one is up."""
        try :

            async with aiosqlite .connect ("db/tickets.db")as db :
                async with db .execute ("""
                    SELECT embed_title, embed_description, embed_footer, embed_color, embed_image, embed_thumbnail
                    FROM tickets WHERE guild_id = ?
                """,(channel .guild .id ,))as cursor :
                    config =await cursor .fetchone ()

                if not config :
                    logger .error ("TICKET",f"No ticket configuration found for guild {channel.guild.id}")
                    return None

                async with db .execute ("SELECT message_id FROM ticket_panels WHERE channel_id = ?",(channel .id ,))as cursor :
                    old_panels =await cursor .fetchall ()

            categories =await self .get_panel_categories (channel .guild .id )

            embed =discord .Embed (
            title =config [0 ]or "🎫 Create a Support Ticket",
            description =config [1 ]or "Need help? Click the button below to create a ticket and our support team will assist you!",
            color =config [3 ]or 0x000000
            )
            embed .set_footer (text =config [2 ]or self .bot .user .name )
            embed .timestamp =discord .utils .utcnow ()

            if config [5 ]:
                embed .set_thumbnail (url =config [5 ])
            elif self .bot .user .avatar :
                embed .set_thumbnail (url =self .bot .user .avatar .url )

            if config [4 ]:
                embed .set_image (url =config [4 ])

            try :
                message =await channel.send(view=V2.from_view(embed, self .build_panel_view (categories ,channel .guild .id ,panel_type )))
            except discord .HTTPException as e :
                if e .status !=400 :
                    raise
                # Usually an emoji the bot cannot use: a plain panel beats no panel.
                logger .warn ("TICKET",f"Panel rejected in {channel.id}, retrying with default emojis: {e}")
                categories =[(name ,"🎫")for name ,_ in categories ]
                message =await channel.send(view=V2.from_view(embed, self .build_panel_view (categories ,channel .guild .id ,panel_type )))

            async with aiosqlite .connect ("db/tickets.db")as db :
                await db .execute ("""
                    INSERT OR REPLACE INTO ticket_panels
                    (guild_id, channel_id, message_id, panel_type, created_at)
                    VALUES (?, ?, ?, ?, ?)
                """,(
                channel .guild .id ,
                channel .id ,
                message .id ,
                panel_type ,
                datetime .datetime .utcnow ().isoformat ()
                ))
                await db .commit ()

            for message_id ,in old_panels :
                try :
                    await channel .get_partial_message (message_id ).delete ()
                except discord .HTTPException as e :
                    logger .warn ("TICKET",f"Could not delete old panel message {message_id}: {e}")

            return message

        except Exception as e :
            logger .error ("TICKET",f"Error sending ticket panel: {e}")
            import traceback
            logger .error ("TICKET",f"Full traceback: {traceback.format_exc()}")
            return None

class TicketSetupView(discord.ui.LayoutView):
    """Compact setup card: **one** dropdown + **two** buttons.

    The dropdown is labelled *Customize your panel* and is the single entry
    point for every setting: panel channel, support role, open category, close
    category, log channel and the panel's own name/description.  Picking an
    option opens a small ephemeral picker (channel select, role select or
    modal); the card above re-renders with the new value so the operator can
    see the whole configuration at a glance.

    ``setup_data`` keeps the same keys the persistence layer already used
    (``panel_channel`` / ``support_role`` / ``log_channel``) and adds
    ``open_category`` / ``close_category`` / ``panel_title`` /
    ``panel_description``.
    """

    def __init__(self, author: discord.Member, guild: discord.Guild, cog):
        super().__init__(timeout=300)
        self.author = author
        self.guild = guild
        self.cog = cog
        self.message = None
        self.finishing = False
        self.setup_data = {
            'panel_channel': None,
            'support_role': None,
            'log_channel': None,
            'open_category': None,
            'close_category': None,
            'panel_title': None,
            'panel_description': None,
        }
        self._build()

    # ------------------------------------------------------------------ render
    def _summary(self) -> str:
        data = self.setup_data

        def channel(key):
            value = data.get(key)
            return value.mention if value else "-# not set"

        def role(key):
            value = data.get(key)
            return value.mention if value else "-# not set"

        return (
            f"## {E.TICKET} Ticket System Setup\n"
            f"-# One dropdown, two buttons — done in a minute\n\n"
            f"{E.PIN} **Panel Channel** · {channel('panel_channel')}\n"
            f"{E.USERS} **Support Role** · {role('support_role')}\n"
            f"{E.FOLDER} **Open Category** · {channel('open_category')}\n"
            f"{E.LOCK} **Close Category** · {channel('close_category')}\n"
            f"{E.CLIPBOARD} **Log Channel** · {channel('log_channel')}\n"
            f"{E.PALETTE} **Panel Name** · {data.get('panel_title') or '-# default'}\n\n"
            f"-# Open **Customize your panel** below to change any of these, "
            f"then press **Finish Setup**."
        )

    def _build(self):
        self.clear_items()

        finish_button = discord.ui.Button(
            label="Finish Setup",
            style=discord.ButtonStyle.success,
            emoji=E.VERIFIED,
        )
        finish_button.callback = self.finish_setup

        cancel_button = discord.ui.Button(
            label="Cancel Setup",
            style=discord.ButtonStyle.danger,
            emoji=E.CROSS,
        )
        cancel_button.callback = self.cancel_setup

        self.add_item(V2.container(
            discord.ui.TextDisplay(V2._clamp(self._summary())),
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            discord.ui.ActionRow(SetupConfigSelect(self)),
            discord.ui.ActionRow(finish_button, cancel_button),
        ))

    async def refresh(self):
        """Re-render the card in place after a value changes."""
        if not self.message:
            return
        self._build()
        try:
            await self.message.edit(view=self)
        except Exception as e:
            logger.error("TICKET", f"Error refreshing setup card: {e}")

    # --------------------------------------------------------------- callbacks
    async def cancel_setup(self, interaction: discord.Interaction):
        if interaction.user != self.author:
            await interaction.response.send_message(
                view=V2.simple("Only the command author can cancel setup."), ephemeral=True
            )
            return

        self.stop()

        await interaction.response.edit_message(
            content=None,
            view=V2.simple(
                "No channels were created and nothing was written to the database.\n"
                "Run `ticket setup` again whenever you're ready.",
                title=f"{E.CROSS} Setup Cancelled",
                footer="Ticket system unchanged",
            ),
        )

    async def finish_setup(self, interaction: discord.Interaction):
        if interaction.user != self.author:
            await interaction.response.send_message(
                view=V2.simple("Only the command author can finish setup."), ephemeral=True
            )
            return

        panel_channel = self.setup_data.get('panel_channel')
        support_role = self.setup_data.get('support_role')
        log_channel = self.setup_data.get('log_channel')
        open_category = self.setup_data.get('open_category')
        close_category = self.setup_data.get('close_category')

        if not panel_channel or not support_role:
            missing = []
            if not panel_channel:
                missing.append("panel channel")
            if not support_role:
                missing.append("support role")

            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Please select the missing items: {', '.join(missing)}"),
                ephemeral=True,
            )
            return

        if self.finishing:
            await interaction.response.send_message(
                view=V2.simple("Setup is already being finished."), ephemeral=True
            )
            return
        self.finishing = True

        try:
            await interaction.response.defer()

            if not open_category:
                open_category = discord.utils.get(self.guild.categories, name="🎫 Tickets")
                if not open_category:
                    open_category = await self.guild.create_category(
                        "🎫 Tickets",
                        overwrites={
                            self.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                            support_role: discord.PermissionOverwrite(
                                view_channel=True,
                                manage_channels=True,
                                manage_permissions=True,
                            ),
                            self.guild.me: discord.PermissionOverwrite(
                                view_channel=True,
                                manage_channels=True,
                                manage_permissions=True,
                            ),
                        },
                    )

            if not close_category:
                close_category = discord.utils.get(self.guild.categories, name="🎫 Closed")
                if not close_category:
                    close_category = await self.guild.create_category(
                        "🎫 Closed",
                        overwrites={
                            self.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                            support_role: discord.PermissionOverwrite(view_channel=True),
                            self.guild.me: discord.PermissionOverwrite(
                                view_channel=True,
                                manage_channels=True,
                            ),
                        },
                    )

            panel_title = self.setup_data.get('panel_title') or "🎫 Create a Support Ticket"
            panel_description = self.setup_data.get('panel_description') or (
                "Need help? Click the button below to create a ticket and our support team will assist you!"
            )

            async with aiosqlite.connect("db/tickets.db") as db:
                await db.execute("""
                    INSERT OR REPLACE INTO tickets (
                        guild_id, channel_id, role_id, category_id, close_category_id, log_channel_id,
                        embed_title, embed_description, embed_footer, embed_color, embed_image, embed_thumbnail
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    self.guild.id,
                    panel_channel.id,
                    support_role.id,
                    open_category.id,
                    close_category.id,
                    log_channel.id if log_channel else None,
                    panel_title,
                    panel_description,
                    None,
                    0x000000,
                    None,
                    None,
                ))

                await db.execute("""
                    INSERT OR REPLACE INTO ticket_support_roles (guild_id, role_id)
                    VALUES (?, ?)
                """, (self.guild.id, support_role.id))

                await db.commit()

            self.stop()

            channel = self.guild.get_channel(panel_channel.id)
            panel = await self.cog.send_ticket_panel(channel, "dropdown") if channel else None

            await interaction.followup.edit_message(
                content=None,
                message_id=self.message.id,
                view=V2.card(
                    title=f"{E.VERIFIED} Ticket System Setup Complete",
                    description=(
                        f"The ticket panel is live in {panel_channel.mention}." if panel else
                        f"{E.WARN} Everything is saved, but I could not post the panel in {panel_channel.mention}. "
                        "Check my permissions there, then run `ticket panel-send` in that channel."
                    ),
                    fields=[
                        ("Panel Channel", panel_channel.mention),
                        ("Support Role", support_role.mention),
                        ("Open Category", open_category.mention),
                        ("Close Category", close_category.mention),
                        ("Log Channel", log_channel.mention if log_channel else "Not set"),
                    ],
                    footer="Next: ticket category-add · ticket panel-edit",
                ),
            )

        except Exception as e:
            self.finishing = False
            logger.error("TICKET", f"Error finishing setup: {e}")
            await interaction.followup.send(view=V2.simple(f"{E.ERROR} Setup error: {str(e)}"), ephemeral=True)


class SetupConfigSelect(discord.ui.Select):
    """The single "Customize your panel" dropdown."""

    def __init__(self, parent: TicketSetupView):
        self.parent_view = parent
        super().__init__(
            placeholder="Customize your panel",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label="Panel Channel",
                    value="panel_channel",
                    description="Where the ticket panel is posted",
                    emoji=E.PIN,
                ),
                discord.SelectOption(
                    label="Support Role",
                    value="support_role",
                    description="Who can see, claim and close tickets",
                    emoji=E.USERS,
                ),
                discord.SelectOption(
                    label="Open Category",
                    value="open_category",
                    description="Category new ticket channels are created in",
                    emoji=E.FOLDER,
                ),
                discord.SelectOption(
                    label="Close Category",
                    value="close_category",
                    description="Category closed tickets are moved to",
                    emoji=E.LOCK,
                ),
                discord.SelectOption(
                    label="Log Channel",
                    value="log_channel",
                    description="Where transcripts and ticket events are logged",
                    emoji=E.CLIPBOARD,
                ),
                discord.SelectOption(
                    label="Panel Name & Description",
                    value="panel_text",
                    description="The title and text shown on the ticket panel",
                    emoji=E.PALETTE,
                ),
            ],
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.user != self.parent_view.author:
            await interaction.response.send_message(
                view=V2.simple("Only the command author can configure the ticket system."),
                ephemeral=True,
            )
            return

        key = self.values[0]

        if key == "panel_text":
            await interaction.response.send_modal(SetupPanelModal(self.parent_view))
            return

        await interaction.response.send_message(
            view=SetupValueView(self.parent_view, key), ephemeral=True
        )


class SetupValueView(discord.ui.LayoutView):
    """Ephemeral picker shown after choosing an entry from the setup dropdown."""

    LABELS = {
        "panel_channel": ("Panel Channel", "Pick the text channel the ticket panel will live in."),
        "support_role": ("Support Role", "Pick the role that should see, claim and close tickets."),
        "open_category": ("Open Category", "Pick the category that new ticket channels are created in."),
        "close_category": ("Close Category", "Pick the category closed tickets are moved to."),
        "log_channel": ("Log Channel", "Pick the text channel transcripts and ticket events are logged to."),
    }

    def __init__(self, parent: TicketSetupView, key: str):
        super().__init__(timeout=180)
        self.parent_view = parent
        self.key = key
        title, hint = self.LABELS.get(key, ("Configure", "Pick a value."))

        if key == "support_role":
            component = SetupRoleSelect(parent)
        elif key in ("open_category", "close_category"):
            component = SetupChannelSelect(parent, key, [discord.ChannelType.category])
        else:
            component = SetupChannelSelect(parent, key, [discord.ChannelType.text])

        self.add_item(V2.container(
            discord.ui.TextDisplay(f"## {E.SETTINGS} {title}\n{hint}"),
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            discord.ui.ActionRow(component),
        ))


class SetupChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, parent: TicketSetupView, key: str, channel_types):
        self.parent_view = parent
        self.key = key
        super().__init__(
            placeholder="Select a channel",
            channel_types=channel_types,
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.user != self.parent_view.author:
            await interaction.response.send_message(
                view=V2.simple("Only the command author can select channels."), ephemeral=True
            )
            return

        selected = self.values[0]
        self.parent_view.setup_data[self.key] = selected
        await self.parent_view.refresh()

        await interaction.response.edit_message(
            content=None,
            view=V2.simple(
                f"Saved as {selected.mention}.",
                title=f"{E.CHECK} Updated",
                footer="Change anything else from the setup card",
            ),
        )


class SetupRoleSelect(discord.ui.RoleSelect):
    def __init__(self, parent: TicketSetupView):
        self.parent_view = parent
        super().__init__(placeholder="Select the support role", min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        if interaction.user != self.parent_view.author:
            await interaction.response.send_message(
                view=V2.simple("Only the command author can select roles."), ephemeral=True
            )
            return

        selected = self.values[0]
        self.parent_view.setup_data['support_role'] = selected
        await self.parent_view.refresh()

        await interaction.response.edit_message(
            content=None,
            view=V2.simple(
                f"Saved as {selected.mention}.",
                title=f"{E.CHECK} Updated",
                footer="Change anything else from the setup card",
            ),
        )


class SetupPanelModal(discord.ui.Modal):
    def __init__(self, parent: TicketSetupView):
        super().__init__(title="Panel Name & Description")
        self.parent_view = parent

        self.panel_title = discord.ui.TextInput(
            label="Panel Title",
            placeholder="🎫 Create a Support Ticket",
            default=parent.setup_data.get('panel_title') or "🎫 Create a Support Ticket",
            max_length=256,
        )
        self.add_item(self.panel_title)

        self.panel_description = discord.ui.TextInput(
            label="Panel Description",
            placeholder="Need help? Click the button below to create a ticket...",
            default=parent.setup_data.get('panel_description') or (
                "Need help? Click the button below to create a ticket and our support team will assist you!"
            ),
            style=discord.TextStyle.paragraph,
            max_length=2048,
        )
        self.add_item(self.panel_description)

    async def on_submit(self, interaction: discord.Interaction):
        self.parent_view.setup_data['panel_title'] = self.panel_title.value
        self.parent_view.setup_data['panel_description'] = self.panel_description.value
        await self.parent_view.refresh()

        await interaction.response.send_message(
            view=V2.simple(
                "Panel title and description saved.",
                title=f"{E.CHECK} Updated",
                footer="Press Finish Setup on the card to apply",
            ),
            ephemeral=True,
        )



class PanelEditView (discord .ui .LayoutView ):
    """Single-button card that opens :class:`PanelCustomizationModal`.

    The setup card only carries the two dropdowns and the two setup buttons, so
    panel styling moved here — reachable with ``ticket panel-edit``.
    """

    def __init__ (self ,author ,config ):
        super ().__init__ (timeout =120 )
        self .author =author
        self .config =config

        edit_button =discord .ui .Button (
        label ="Edit Panel",
        style =discord .ButtonStyle .primary ,
        emoji =E.PENCIL
        )
        edit_button .callback =self .open_editor

        self .add_item (V2.container (
        discord .ui .TextDisplay (
        f"## {E.PALETTE} Ticket Panel Editor\n"
        f"-# Title, description, colour, image and thumbnail\n\n"
        f"Press the button below to open the editor."
        ),
        discord .ui .Separator (spacing =discord .SeparatorSpacing .small ),
        discord .ui .ActionRow (edit_button ),
        ))

    async def open_editor (self ,interaction :discord .Interaction ):
        if interaction .user !=self .author :
            await interaction .response .send_message (view=V2.simple("Only the command author can edit the panel."),ephemeral =True )
            return

        await interaction .response .send_modal (PanelCustomizationModal (self .config ))

class PanelCustomizationModal (discord .ui .Modal ):
    def __init__ (self ,config ):
        """``config`` is the saved (title, description, image, thumbnail, color)."""
        super ().__init__ (title ="Customize Ticket Panel")
        title ,description ,image ,thumbnail ,color =config

        self .panel_title =discord .ui .TextInput (
        label ="Panel Title",
        placeholder ="🎫 Create a Support Ticket",
        default =(title or "🎫 Create a Support Ticket")[:256 ],
        max_length =256
        )
        self .add_item (self .panel_title )

        self .panel_description =discord .ui .TextInput (
        label ="Panel Description",
        placeholder ="Need help? Click the button below to create a ticket...",
        default =(description or "Need help? Click the button below to create a ticket and our support team will assist you!")[:2048 ],
        style =discord .TextStyle .paragraph ,
        max_length =2048
        )
        self .add_item (self .panel_description )

        self .panel_image =discord .ui .TextInput (
        label ="Panel Image URL (optional)",
        placeholder ="https://example.com/image.png",
        default =image or None ,
        required =False ,
        max_length =500
        )
        self .add_item (self .panel_image )

        self .panel_thumbnail =discord .ui .TextInput (
        label ="Panel Thumbnail URL (optional)",
        placeholder ="https://example.com/thumbnail.png",
        default =thumbnail or None ,
        required =False ,
        max_length =500
        )
        self .add_item (self .panel_thumbnail )

        self .embed_color =discord .ui .TextInput (
        label ="Embed Color (hex code)",
        placeholder ="#000000",
        default =f"{color or 0:06X}",
        max_length =7
        )
        self .add_item (self .embed_color )

    async def on_submit (self ,interaction :discord .Interaction ):
        try :

            color_hex =self .embed_color .value .lstrip ('#')
            try :
                color_int =int (color_hex ,16 )if color_hex else 0
                if not 0 <=color_int <=0xFFFFFF :
                    raise ValueError
            except ValueError :
                await interaction .response .send_message (view=V2.simple(f"{E.ERROR} Invalid color code. Please use a valid hex color (e.g., #FF0000 or FF0000)."),ephemeral =True )
                return

            for url in (self .panel_image .value ,self .panel_thumbnail .value ):
                if url and not url .startswith (("https://","http://")):
                    await interaction .response .send_message (view=V2.simple(f"{E.ERROR} Image links must start with `https://`."),ephemeral =True )
                    return

            await interaction .response .defer (ephemeral =True ,thinking =True )

            async with aiosqlite .connect ("db/tickets.db")as db :
                await db .execute ("""
                    UPDATE tickets SET
                    embed_title = ?, embed_description = ?, embed_color = ?,
                    embed_image = ?, embed_thumbnail = ?
                    WHERE guild_id = ?
                """,(
                self .panel_title .value ,
                self .panel_description .value ,
                color_int ,
                self .panel_image .value if self .panel_image .value else None ,
                self .panel_thumbnail .value if self .panel_thumbnail .value else None ,
                interaction .guild .id
                ))
                await db .commit ()

            text =f"{E.VERIFIED} Panel customization saved successfully!"
            cog =interaction .client .get_cog ("AdvancedTicketSystem")
            if cog :
                refreshed ,total =await cog .refresh_all_panels (interaction .guild )
                if refreshed <total :
                    text +=f"\n{E.WARN} {total - refreshed} panel(s) could not be updated and still show the old design. Check the image links."
            await interaction .followup .send (view=V2.simple(text ),ephemeral =True )

        except Exception as e :
            logger .error ("TICKET",f"Error saving panel customization: {e}")
            reply =interaction .followup .send if interaction .response .is_done ()else interaction .response .send_message
            await reply (view=V2.simple(f"{E.ERROR} Could not save the panel."),ephemeral =True )

class TicketDropdownView (discord .ui .View ):
    def __init__ (self ,categories ,guild_id =None ):
        super ().__init__ (timeout =None )
        self .add_item (TicketDropdown (categories ,guild_id ))

class TicketDropdown (discord .ui .Select ):
    def __init__ (self ,categories ,guild_id =None ):

        if not categories :
            categories =[("General","🎫")]

        self .guild_id =guild_id

        options =[]
        for name ,emoji in categories [:25 ]:

            if not emoji or not isinstance (emoji ,str ):
                emoji ="🎫"
            if not name or not isinstance (name ,str ):
                name ="General"

            emoji =_panel_emoji (emoji )

            try :
                options .append (discord .SelectOption (
                label =str (name )[:100 ],
                emoji =str (emoji ),
                description =f"Create a {str(name).lower()} ticket"[:100 ],
                value =str (name )
                ))
            except Exception as e :
                logger .error ("TICKET",f"Error creating select option for {name}: {e}")

                options .append (discord .SelectOption (
                label ="General",
                emoji ="🎫",
                description ="Create a general support ticket",
                value ="General"
                ))

        if not options :
            options =[discord .SelectOption (
            label ="General",
            emoji ="🎫",
            description ="Create a general support ticket",
            value ="General"
            )]

        if guild_id :
            custom_id =f"ticket_dropdown_{guild_id}"
        else :
            custom_id ="ticket_dropdown_persistent"

        try :
            super ().__init__ (
            placeholder ="🎫 Select a category to create a ticket...",
            options =options ,
            custom_id =custom_id
            )
        except Exception as e :
            logger .error ("TICKET",f"Error initializing dropdown: {e}")

            super ().__init__ (
            placeholder ="🎫 Select a category to create a ticket...",
            options =[discord .SelectOption (
            label ="General",
            emoji ="🎫",
            description ="Create a general support ticket",
            value ="General"
            )],
            custom_id =custom_id
            )

    async def callback (self ,interaction :discord .Interaction ):
        cog =interaction .client .get_cog ("AdvancedTicketSystem")
        if cog :
            modal =TicketModal (self .values [0 ])
            await interaction .response .send_modal (modal )

class TicketButtonView (discord .ui .View ):
    def __init__ (self ,categories ,guild_id =None ):
        super ().__init__ (timeout =None )

        if not categories :
            categories =[("General","🎫")]

        for i ,(name ,emoji )in enumerate (categories [:25 ]):

            if not emoji :
                emoji ="🎫"
            if not name :
                name ="General"

            button =TicketButton (name ,emoji ,i ,guild_id )
            self .add_item (button )

class TicketButton (discord .ui .Button ):
    def __init__ (self ,category :str ,emoji :str ,index :int ,guild_id =None ):
        row =index //5

        emoji =_panel_emoji (emoji )

        if guild_id :
            custom_id =f"ticket_button_{category}_{guild_id}"
        else :
            custom_id =f"ticket_button_{category}_persistent"
        if len (custom_id )>100 :
            custom_id =f"ticket_button_{hashlib .sha256 (category .encode ()).hexdigest ()[:32 ]}_{guild_id}"

        super ().__init__ (
        label =category [:80 ],
        emoji =emoji ,
        style =discord .ButtonStyle .primary ,
        custom_id =custom_id ,
        row =row
        )
        self .category =category

    async def callback (self ,interaction :discord .Interaction ):
        cog =interaction .client .get_cog ("AdvancedTicketSystem")
        if cog :
            modal =TicketModal (self .category )
            await interaction .response .send_modal (modal )

class TicketModal (discord .ui .Modal ):
    def __init__ (self ,category :str ):
        super ().__init__ (title =f"Create {category [:31 ]} Ticket")
        self .category =category

        self .reason =discord .ui .TextInput (
        label ="Reason for ticket",
        placeholder ="Please describe your issue...",
        style =discord .TextStyle .paragraph ,
        max_length =1000 ,
        required =True
        )
        self .add_item (self .reason )

    async def on_submit (self ,interaction :discord .Interaction ):
        cog =interaction .client .get_cog ("AdvancedTicketSystem")
        if cog :
            await cog .create_ticket_channel (interaction ,self .category ,self .reason .value )

async def _ticket_closed_near(db, moment: datetime.datetime, where: str, params) -> Optional[Dict[str, Any]]:
    """The closed ticket matching ``where`` that was closed within ten minutes of ``moment``."""
    db.row_factory = aiosqlite.Row
    async with db.execute(
        f"SELECT * FROM ticket_instances WHERE {where} AND closed_at IS NOT NULL", params
    ) as cursor:
        rows = await cursor.fetchall()

    def distance(row):
        return abs((_unix(row['closed_at']) or 0) - moment.timestamp())

    nearest = min(rows, key=distance, default=None)
    return dict(nearest) if nearest and distance(nearest) <= 600 else None


def _unix(value):
    """ISO timestamp string -> unix seconds, or ``None`` when unparseable."""
    try:
        dt = datetime.datetime.fromisoformat(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return int(dt.timestamp())
    except Exception:
        return None


def build_ticket_card(guild: discord.Guild, info: Dict[str, Any]) -> discord.ui.LayoutView:
    """The pinned card at the top of every ticket channel.

    Mirrors the reference layout: title, who created it, the ticket's identity
    block, a rule, a timing/status block, a rule, a footer, then the four
    actions — **Claim**, **Change Details**, **Staff Panel**, **Close**.
    """
    number = info.get('ticket_number') or 0
    creator = guild.get_member(info.get('creator_id')) if guild else None
    claimer = guild.get_member(info.get('claimer_id')) if guild and info.get('claimer_id') else None
    created = _unix(info.get('created_at'))
    category = info.get('category') or "General"
    reason = info.get('reason') or "No reason provided"
    priority = (info.get('priority') or "medium").title()
    status = (info.get('status') or "open").title()

    identity = (
        f"## {E.TICKET} Support Ticket\n"
        f"-# Created by {creator.mention if creator else 'unknown'}\n\n"
        f"{E.CLIPBOARD} **Ticket ID** · `#{number:06d}`\n"
        f"{E.FOLDER} **Category** · {category}\n"
        f"{E.NOTE} **Reason** · {reason}\n"
        f"{E.BOLT} **Priority** · {priority}\n"
        f"{E.USER} **Claimed by** · {claimer.mention if claimer else 'Unclaimed'}"
    )

    timing = (
        f"{E.CLOCK} Opened {f'<t:{created}:R>' if created else 'unknown'} · "
        f"{E.CHAT} Status · {status}"
    )

    footer = f"-# {guild.name if guild else 'Ticket System'} · {E.TICKET} Ticket #{number:06d}"

    container = V2.container(
        discord.ui.TextDisplay(V2._clamp(identity)),
        discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
        discord.ui.TextDisplay(V2._clamp(timing)),
        discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
        discord.ui.TextDisplay(footer),
        discord.ui.ActionRow(
            TicketControlView.claim_button(),
            TicketControlView.change_button(),
            TicketControlView.staff_button(),
            TicketControlView.close_button(),
        ),
    )

    layout = discord.ui.LayoutView(timeout=None)
    layout.add_item(container)
    return layout


class TicketControlView(discord.ui.LayoutView):
    """Persistent action row attached to the pinned ticket card."""

    def __init__(self):
        super().__init__(timeout=None)
        # A registered instance of the four persistent buttons, so interactions
        # still route correctly after a restart.
        self.add_item(discord.ui.ActionRow(
            self.claim_button(),
            self.change_button(),
            self.staff_button(),
            self.close_button(),
        ))

    # -- button factories (also used by :func:`build_ticket_card`) ----------
    @staticmethod
    def claim_button() -> discord.ui.Button:
        button = discord.ui.Button(
            label="Claim", style=discord.ButtonStyle.success,
            emoji=E.CLAIM, custom_id="ticket_control_claim",
        )
        button.callback = TicketControlView.on_claim
        return button

    @staticmethod
    def change_button() -> discord.ui.Button:
        button = discord.ui.Button(
            label="Change Details", style=discord.ButtonStyle.secondary,
            emoji=E.REFRESH, custom_id="ticket_control_change",
        )
        button.callback = TicketControlView.on_change
        return button

    @staticmethod
    def staff_button() -> discord.ui.Button:
        button = discord.ui.Button(
            label="Staff Panel", style=discord.ButtonStyle.secondary,
            emoji=E.SETTINGS, custom_id="ticket_control_staff_panel",
        )
        button.callback = TicketControlView.on_staff
        return button

    @staticmethod
    def close_button() -> discord.ui.Button:
        button = discord.ui.Button(
            label="Close", style=discord.ButtonStyle.danger,
            emoji=E.CROSS, custom_id="ticket_control_close",
        )
        button.callback = TicketControlView.on_close
        return button

    # -- callbacks ---------------------------------------------------------
    @staticmethod
    async def _guard(interaction: discord.Interaction, staff_only: bool = False):
        cog = interaction.client.get_cog("AdvancedTicketSystem")
        if not cog:
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Ticket system not available."), ephemeral=True
            )
            return None

        if not await is_ticket_channel(cog.bot, interaction.channel):
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} This can only be used in ticket channels."), ephemeral=True
            )
            return None

        if staff_only and not await user_has_support_role(cog.bot, interaction.user):
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Only staff can use this."), ephemeral=True
            )
            return None

        return cog

    @staticmethod
    async def on_claim(interaction: discord.Interaction):
        cog = await TicketControlView._guard(interaction, staff_only=True)
        if not cog:
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, message = await cog.claim_ticket_for(interaction)
        await interaction.followup.send(
            view=V2.simple(message, title=f"{E.CLAIM} Claim Ticket" if ok else f"{E.ERROR} Cannot Claim"),
            ephemeral=True,
        )

    @staticmethod
    async def on_change(interaction: discord.Interaction):
        cog = await TicketControlView._guard(interaction)
        if not cog:
            return

        if not await cog.can_manage_ticket(interaction.user, interaction.channel):
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} You don't have permission to change this ticket."),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(view=ChangeDetailsView(), ephemeral=True)

    @staticmethod
    async def on_staff(interaction: discord.Interaction):
        cog = await TicketControlView._guard(interaction, staff_only=True)
        if not cog:
            return

        await interaction.response.send_message(view=StaffPanelView(), ephemeral=True)

    @staticmethod
    async def on_close(interaction: discord.Interaction):
        cog = await TicketControlView._guard(interaction)
        if not cog:
            return

        if not await cog.can_manage_ticket(interaction.user, interaction.channel):
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} You don't have permission to close this ticket."),
                ephemeral=True,
            )
            return

        if await cog.is_closed(interaction.channel.id):
            await interaction.response.send_message(view=V2.simple(CLOSED_TICKET), ephemeral=True)
            return

        await interaction.response.send_message(
            view=TicketCloseConfirmView(interaction.user, cog), ephemeral=True
        )


class ChangeDetailsView(discord.ui.LayoutView):
    """Ephemeral "what do you want to change?" card with one dropdown."""

    def __init__(self):
        super().__init__(timeout=180)
        self.add_item(V2.container(
            discord.ui.TextDisplay(
                f"## {E.PENCIL} Change Details\n"
                f"Choose which ticket detail you want to update."
            ),
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            discord.ui.ActionRow(ChangeDetailSelect()),
        ))


class ChangeDetailSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(
            placeholder="Select what you want to change",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label="Reason", value="reason",
                    description="What this ticket is about", emoji=E.NOTE,
                ),
                discord.SelectOption(
                    label="Category", value="category",
                    description="Which queue this ticket belongs to", emoji=E.FOLDER,
                ),
                discord.SelectOption(
                    label="Priority", value="priority",
                    description="low / medium / high / urgent", emoji=E.BOLT,
                ),
            ],
        )

    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("AdvancedTicketSystem")
        if not cog:
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Ticket system not available."), ephemeral=True
            )
            return

        key = self.values[0]
        info = await cog.get_ticket_info(interaction.channel.id) or {}
        current = str(info.get(key) or "")

        await interaction.response.send_modal(ChangeDetailModal(key, current))


class ChangeDetailModal(discord.ui.Modal):
    LABELS = {
        "reason": ("Reason for this ticket", 1000),
        "category": ("Category name", 100),
        "priority": ("Priority (low / medium / high / urgent)", 20),
    }

    def __init__(self, key: str, current: str):
        label, limit = self.LABELS.get(key, ("New value", 100))
        super().__init__(title=f"Change {key.title()}")
        self.key = key
        self.value = discord.ui.TextInput(
            label=label,
            default=current[:limit] or None,
            required=True,
            max_length=limit,
            style=discord.TextStyle.paragraph if key == "reason" else discord.TextStyle.short,
        )
        self.add_item(self.value)

    async def on_submit(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("AdvancedTicketSystem")
        if not cog:
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Ticket system not available."), ephemeral=True
            )
            return

        value = (self.value.value or "").strip()

        if self.key == "priority" and value.lower() not in ("low", "medium", "high", "urgent"):
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Priority must be one of: low, medium, high, urgent."),
                ephemeral=True,
            )
            return

        if not value:
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} The value cannot be empty."), ephemeral=True
            )
            return

        column = {"reason": "reason", "category": "category", "priority": "priority"}[self.key]

        await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            async with aiosqlite.connect("db/tickets.db") as db:
                await db.execute(
                    f"UPDATE ticket_instances SET {column} = ? WHERE channel_id = ?",
                    (value.lower() if self.key == "priority" else value, interaction.channel.id),
                )
                await db.commit()

            await cog.refresh_ticket_card(interaction.channel)

            await interaction.followup.send(
                view=V2.simple(
                    f"**{self.key.title()}** is now `{value}`.",
                    title=f"{E.CHECK} Ticket Updated",
                ),
                ephemeral=True,
            )

        except Exception as e:
            logger.error("TICKET", f"Error changing ticket detail: {e}")
            await interaction.followup.send(
                view=V2.simple(f"{E.ERROR} Could not update the ticket."), ephemeral=True
            )


class StaffPanelView(discord.ui.LayoutView):
    """Ephemeral staff toolbox: transcript, rename, claim, transfer, add member."""

    def __init__(self):
        super().__init__(timeout=180)

        transcript_button = discord.ui.Button(
            label="Save Transcript", style=discord.ButtonStyle.primary,
            emoji=E.FILE, custom_id="staff_panel_save_transcript",
        )
        transcript_button.callback = self.save_transcript

        rename_button = discord.ui.Button(
            label="Rename", style=discord.ButtonStyle.secondary,
            emoji=E.PENCIL, custom_id="staff_panel_rename_ticket",
        )
        rename_button.callback = self.rename_ticket

        claim_button = discord.ui.Button(
            label="Claim", style=discord.ButtonStyle.success,
            emoji=E.CLAIM, custom_id="staff_panel_claim_ticket",
        )
        claim_button.callback = self.claim_ticket

        transfer_button = discord.ui.Button(
            label="Transfer", style=discord.ButtonStyle.secondary,
            emoji=E.REFRESH, custom_id="staff_panel_transfer_ticket",
        )
        transfer_button.callback = self.transfer_ticket

        self.add_item(V2.container(
            discord.ui.TextDisplay(
                f"## {E.SETTINGS} Staff Panel\n"
                f"-# Actions for this ticket\n\n"
                f"{E.FILE} **Save Transcript** — archive the conversation\n"
                f"{E.PENCIL} **Rename** — change the channel name\n"
                f"{E.CLAIM} **Claim** — take ownership of this ticket\n"
                f"{E.REFRESH} **Transfer** — hand it to another staff member\n"
                f"{E.USER} **Add member** — give someone access below"
            ),
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            discord.ui.ActionRow(transcript_button, rename_button, claim_button, transfer_button),
            discord.ui.ActionRow(StaffAddUserSelect()),
        ))

    async def save_transcript(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("AdvancedTicketSystem")
        if not cog:
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Ticket system not available."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            transcript = await cog.generate_transcript(interaction.channel)
            info = await cog.get_ticket_info(interaction.channel.id) or {}
            number = info.get('ticket_number', 'unknown')

            file = discord.File(
                io.StringIO(transcript),
                filename=f"ticket-{number}-transcript.html",
            )

            async with aiosqlite.connect("db/tickets.db") as db:
                async with db.execute(
                    "SELECT log_channel_id FROM tickets WHERE guild_id = ?", (interaction.guild.id,)
                ) as cursor:
                    row = await cursor.fetchone()

            log_channel = interaction.guild.get_channel(row[0]) if row and row[0] else None
            delivered = False

            if log_channel:
                try:
                    await log_channel.send(
                        file=discord.File(
                            io.StringIO(transcript),
                            filename=f"ticket-{number}-transcript.html",
                        ),
                        view=_attach_file(V2.simple(
                            f"Transcript saved by {interaction.user.mention}.",
                            title=f"{E.FILE} Ticket #{number} Transcript",
                        ), f"ticket-{number}-transcript.html"),
                    )
                    delivered = True
                except Exception as e:
                    logger.error("TICKET", f"Error sending transcript to log channel: {e}")

            note = (
                f"Saved to {log_channel.mention}." if delivered
                else "No log channel is configured, so here it is directly."
            )

            await interaction.followup.send(
                file=file,
                view=_attach_file(
                    V2.simple(note, title=f"{E.FILE} Transcript Ready"), f"ticket-{number}-transcript.html"
                ),
                ephemeral=True,
            )

        except Exception as e:
            logger.error("TICKET", f"Error saving transcript: {e}")
            await interaction.followup.send(
                view=V2.simple(f"{E.ERROR} Could not generate the transcript."), ephemeral=True
            )

    async def rename_ticket(self, interaction: discord.Interaction):
        await interaction.response.send_modal(RenameTicketModal())

    async def claim_ticket(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("AdvancedTicketSystem")
        if not cog:
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Ticket system not available."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, message = await cog.claim_ticket_for(interaction)
        await interaction.followup.send(
            view=V2.simple(message, title=f"{E.CLAIM} Claim Ticket" if ok else f"{E.ERROR} Cannot Claim"),
            ephemeral=True,
        )

    async def transfer_ticket(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("AdvancedTicketSystem")
        if not cog:
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Ticket system not available."), ephemeral=True
            )
            return

        info = await cog.get_ticket_info(interaction.channel.id) or {}

        if not info.get('claimer_id'):
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} This ticket is not claimed yet."), ephemeral=True
            )
            return

        if info['claimer_id'] != interaction.user.id:
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} You can only transfer tickets you have claimed."),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(view=TransferTicketView(), ephemeral=True)


class StaffAddUserSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(placeholder="Add a member to this ticket", min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        member = self.values[0]

        try:
            await interaction.channel.set_permissions(
                member,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
            )
            await interaction.response.send_message(
                view=V2.simple(
                    f"{member.mention} can now see and write in this ticket.",
                    title=f"{E.CHECK} Member Added",
                ),
                ephemeral=True,
            )
        except Exception as e:
            logger.error("TICKET", f"Error adding member to ticket: {e}")
            await interaction.response.send_message(
                view=V2.simple(f"{E.ERROR} Could not add that member."), ephemeral=True
            )



class RenameTicketModal (discord .ui .Modal ):
    def __init__ (self ):
        super ().__init__ (title ="Rename Ticket")

        self .new_name =discord .ui .TextInput (
        label ="New Channel Name",
        placeholder ="Enter new channel name...",
        required =True ,
        max_length =100
        )
        self .add_item (self .new_name )

    async def on_submit (self ,interaction :discord .Interaction ):
        try :
            await interaction .response .defer (thinking =True )
            old_name =interaction .channel .name
            await _rename_channel (interaction .channel ,self .new_name .value )

            cog =interaction .client .get_cog ("AdvancedTicketSystem")
            embed =cog .create_branded_embed (
            "✏️ Ticket Renamed",
            f"**Old name:** {old_name}\n**New name:** {self.new_name.value}"
            )

            await interaction.followup.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error ("TICKET",f"Error renaming ticket: {e}")
            reason =str (e )if isinstance (e ,RuntimeError )else "Check the name and my permissions."
            await interaction .followup .send (view=V2.simple(f"{E.ERROR} Could not rename this ticket. {reason}"))

class TransferTicketView (discord .ui .View ):
    def __init__ (self ):
        super ().__init__ (timeout =None )
        self .add_item (TransferUserSelect ())

class TransferUserSelect (discord .ui .UserSelect ):
    def __init__ (self ):
        super ().__init__ (
        placeholder ="Select a staff member...",
        max_values =1 ,
        custom_id ="transfer_ticket_user_select"
        )

    async def callback (self ,interaction :discord .Interaction ):
        cog =interaction .client .get_cog ("AdvancedTicketSystem")
        if not cog :
            await interaction .response .send_message (view=V2.simple(f"{E.ERROR} Ticket system not available."),ephemeral =True )
            return

        selected_user =self .values [0 ]

        if not await user_has_support_role (cog .bot ,selected_user ):
            await interaction .response .send_message (view=V2.simple(f"{E.ERROR} Selected user is not a staff member."),ephemeral =True )
            return

        try :

            async with aiosqlite .connect ("db/tickets.db")as db :
                await db .execute ("""
                    UPDATE ticket_instances
                    SET claimer_id = ?, claimed_at = ?
                    WHERE channel_id = ?
                """,(selected_user .id ,datetime .datetime .utcnow ().isoformat (),interaction .channel .id ))
                await db .commit ()

            embed =cog .create_branded_embed (
            "🔄 Ticket Transferred",
            f"This ticket has been transferred from {interaction.user.mention} to {selected_user.mention}"
            )

            await interaction.response.send_message(view=V2.embed_to_v2(embed))
            await cog .refresh_ticket_card (interaction .channel )

        except Exception as e :
            logger .error ("TICKET",f"Error transferring ticket: {e}")
            if not interaction .response .is_done ():
                await interaction .response .send_message (view=V2.simple(f"{E.ERROR} Could not transfer this ticket."),ephemeral =True )

class RatingSelectOnlyView (discord .ui .View ):
    def __init__ (self ,ticket_info :Dict [str ,Any ]=None ,original_message =None ):
        super ().__init__ (timeout =None )
        self .add_item (RatingSelect (ticket_info ,original_message ))

class RatingSelect (discord .ui .Select ):
    def __init__ (self ,ticket_info :Dict [str ,Any ]=None ,original_message =None ):
        self .ticket_info =ticket_info or {}
        self .original_message =original_message

        options =[
        discord .SelectOption (label ="⭐ 1 Star",description ="Very poor experience",value ="1",emoji ="⭐"),
        discord .SelectOption (label ="⭐⭐ 2 Stars",description ="Poor experience",value ="2",emoji ="⭐"),
        discord .SelectOption (label ="⭐⭐⭐ 3 Stars",description ="Average experience",value ="3",emoji ="⭐"),
        discord .SelectOption (label ="⭐⭐⭐⭐ 4 Stars",description ="Good experience",value ="4",emoji ="⭐"),
        discord .SelectOption (label ="⭐⭐⭐⭐⭐ 5 Stars",description ="Excellent experience",value ="5",emoji ="⭐")
        ]

        super ().__init__ (
        placeholder ="Select your rating...",
        options =options ,
        custom_id ="ticket_rating_select"
        )

    async def callback (self ,interaction :discord .Interaction ):
        try :
            rating =int (self .values [0 ])

            # After a restart one shared instance serves every rating message, so the
            # ticket is looked up for this message and never stored on self.
            ticket_info =self .ticket_info or await self .find_ticket (interaction )

            if not ticket_info :
                await interaction .response .send_message (
                view=V2.simple(f"{E.ERROR} No ticket information found. This rating may have expired."),
                ephemeral =True
                )
                return

            modal =FeedbackModal (rating ,ticket_info ,self .original_message ,interaction .message )
            await interaction .response .send_modal (modal )

        except Exception as e :
            logger .error ("TICKET",f"Error handling rating selection: {e}")
            try :
                await interaction .response .send_message (
                view=V2.simple(f"{E.ERROR} An error occurred while processing your rating. Please try again."),
                ephemeral =True
                )
            except :
                pass

    async def find_ticket (self ,interaction :discord .Interaction )->Optional [Dict [str ,Any ]]:
        async with aiosqlite .connect ("db/tickets.db")as db :
            db .row_factory =aiosqlite .Row
            async with db .execute (
            "SELECT * FROM ticket_instances WHERE rating_message_id = ? AND creator_id = ?",
            (interaction .message .id ,interaction .user .id )
            )as cursor :
                row =await cursor .fetchone ()
            if row :
                return dict (row )

            # Sent before message ids were stored: it went out moments after the ticket closed.
            return await _ticket_closed_near (
            db ,interaction .message .created_at ,"creator_id = ? AND rating_message_id IS NULL",(interaction .user .id ,)
            )

class FeedbackModal (discord .ui .Modal ):
    def __init__ (self ,rating :int ,ticket_info :Dict [str ,Any ],original_message =None ,rating_message =None ):
        super ().__init__ (title =f"Rate Your Experience ({rating}/5)")
        self .rating =rating
        self .ticket_info =ticket_info
        self .original_message =original_message
        self .rating_message =rating_message

        self .feedback =discord .ui .TextInput (
        label ="Additional Feedback (Optional)",
        placeholder ="Tell us about your experience...",
        style =discord .TextStyle .paragraph ,
        max_length =500 ,
        required =False
        )
        self .add_item (self .feedback )

    async def on_submit (self ,interaction :discord .Interaction ):
        try :
            cog =interaction .client .get_cog ("AdvancedTicketSystem")
            if not cog :
                await interaction .response .send_message (view=V2.simple(f"{E.ERROR} Ticket system not available."),ephemeral =True )
                return

            if not self .ticket_info or not isinstance (self .ticket_info ,dict ):
                await interaction .response .send_message (view=V2.simple(f"{E.ERROR} Invalid ticket information."),ephemeral =True )
                return

            ticket_number =self .ticket_info .get ('ticket_number',0 )
            guild_id =self .ticket_info .get ('guild_id',0 )

            if not ticket_number or not guild_id :
                await interaction .response .send_message (view=V2.simple(f"{E.ERROR} Missing ticket information."),ephemeral =True )
                return

            try :
                async with aiosqlite .connect ("db/tickets.db")as db :
                    await db .execute ("""
                        INSERT OR REPLACE INTO ticket_ratings
                        (ticket_id, guild_id, user_id, rating, feedback, rated_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """,(
                    ticket_number ,
                    guild_id ,
                    interaction .user .id ,
                    self .rating ,
                    self .feedback .value or None ,
                    datetime .datetime .utcnow ().isoformat ()
                    ))
                    await db .commit ()
                    logger .info ("TICKET",f"Rating stored for ticket #{ticket_number} by user {interaction.user.id}")
            except Exception as e :
                logger .error ("TICKET",f"Error storing rating for ticket #{ticket_number}: {e}")
                await interaction .response .send_message (view=V2.simple(f"{E.ERROR} Your rating could not be saved. Please try again."),ephemeral =True )
                return

            stars ="⭐"*self .rating

            thank_you_embed =discord .Embed (
            title =f"{E.VERIFIED} Thanks for Rating!",
            description =f"**Rating:** {stars} ({self.rating}/5)\n\nYour feedback has been recorded and will help us improve our support quality. Thank you for taking the time to share your experience!",
            color =0x00FF00
            )
            thank_you_embed .set_footer (text ="We appreciate your feedback!")

            try :
                await interaction.response.edit_message(content=None, view=V2.embed_to_v2(thank_you_embed))
            except :

                await interaction.response.send_message(ephemeral=True, view=V2.embed_to_v2(thank_you_embed))

            try :
                await cog .log_ticket_event (guild_id ,"Rated",{
                'ticket_name':f"Ticket #{ticket_number}",
                'user_id':interaction .user .id ,
                'rating':self .rating ,
                'feedback':self .feedback .value ,
                'ticket_number':ticket_number
                })
            except Exception as e :
                logger .error ("TICKET",f"Error logging rating event: {e}")

        except discord .InteractionResponded :
            logger .warn ("TICKET","Interaction already responded to in feedback modal")
        except Exception as e :
            logger .error ("TICKET",f"Error submitting rating: {e}")
            import traceback
            logger .error ("TICKET",f"Full traceback: {traceback.format_exc()}")

            try :
                await interaction .response .send_message (
                view=V2.simple(f"{E.ERROR} An error occurred while submitting your rating. Please try again."),
                ephemeral =True
                )
            except discord .InteractionResponded :
                try :
                    await interaction .followup .send (
                    view=V2.simple(f"{E.ERROR} An error occurred while submitting your rating. Please try again."),
                    ephemeral =True
                    )
                except :
                    pass

class TicketResetConfirmView (discord .ui .View ):
    def __init__ (self ,author :discord .Member ,cog ,guild :discord .Guild ):
        super ().__init__ (timeout =60 )
        self .author =author
        self .cog =cog
        self .guild =guild

    @discord .ui .button (label ="Confirm Reset",style =discord .ButtonStyle .danger ,emoji =E.WARN,custom_id ="ticket_reset_confirm")
    async def confirm_reset (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        if interaction .user !=self .author :
            await interaction .response .send_message (view=V2.simple("Only the command author can confirm this action."),ephemeral =True )
            return

        try :
            await interaction .response .defer ()

            deleted_channels =0
            deleted_categories =0
            errors =[]
            database_cleared =False

            try :
                async with aiosqlite .connect ("db/tickets.db")as db :

                    async with db .execute ("""
                        SELECT channel_id FROM ticket_instances
                        WHERE guild_id = ?
                    """,(self .guild .id ,))as cursor :
                        all_tickets =await cursor .fetchall ()

                    for channel_id ,in all_tickets :
                        try :
                            channel =self .guild .get_channel (channel_id )
                            if channel :
                                await channel .delete (reason ="Ticket system reset")
                                deleted_channels +=1
                        except Exception as e :
                            errors .append (f"Error deleting ticket channel {channel_id}: {str(e)}")

                    async with db .execute ("""
                        SELECT discord_category_id FROM ticket_categories
                        WHERE guild_id = ?
                    """,(self .guild .id ,))as cursor :
                        categories =await cursor .fetchall ()

                    for category_id ,in categories :
                        if category_id :
                            try :
                                category =self .guild .get_channel (category_id )
                                if category :

                                    # Only leftover tickets: other channels in there are not ours to delete.
                                    for channel in category .channels :
                                        if not re .match (r"Ticket #\d+ \|",getattr (channel ,'topic',None )or ""):
                                            continue
                                        try :
                                            await channel .delete (reason ="Ticket system reset - cleaning category")
                                            deleted_channels +=1
                                        except discord .HTTPException as e :
                                            errors .append (f"Error deleting ticket channel {channel.id}: {e}")

                                    await category .delete (reason ="Ticket system reset")
                                    deleted_categories +=1
                            except Exception as e :
                                errors .append (f"Error deleting category {category_id}: {str(e)}")

                    async with db .execute ("SELECT channel_id, message_id FROM ticket_panels WHERE guild_id = ?",(self .guild .id ,))as cursor :
                        panels =await cursor .fetchall ()

                    for channel_id ,message_id in panels :
                        channel =self .guild .get_channel (channel_id )
                        if channel :
                            try :
                                await channel .get_partial_message (message_id ).delete ()
                            except discord .NotFound :
                                pass
                            except discord .HTTPException as e :
                                errors .append (f"Error deleting panel in {channel.mention}: {e}")

                    tables_to_clear =[
                    "ticket_counters","ticket_panels","ticket_ratings","ticket_instances",
                    "ticket_categories","ticket_support_roles","ticket_cooldowns",
                    "ticket_messages","tickets"
                    ]

                    for table in tables_to_clear :
                        try :
                            await db .execute (f"DELETE FROM {table} WHERE guild_id = ?",(self .guild .id ,))
                        except Exception as e :
                            errors .append (f"Error clearing {table}: {e}")

                    await db .commit ()
                    database_cleared =True

            except Exception as e :
                logger .error ("TICKET",f"Error resetting tickets for guild {self.guild.id}: {e}")
                errors .append (f"Database error: {e}")

            if errors :
                embed =self .cog .create_branded_embed (
                f"{E.WARN} Ticket System Reset Completed with Warnings",
                f"The ticket system for **{self.guild.name}** has been reset with some warnings.\n\n"
                f"**Statistics:**\n"
                f"• Deleted {deleted_channels} ticket channels\n"
                f"• Deleted {deleted_categories} category channels\n"
                f"• Database {'cleared' if database_cleared else 'could NOT be cleared, please try again'}\n\n"
                f"**Warnings ({len(errors)}):**\n"+
                "\n".join ([f"• {error}"for error in errors [:5 ]])+
                (f"\n• ... and {len(errors) - 5} more"if len (errors )>5 else "")+
                f"\n\nYou can now use `ticket setup` to configure a new ticket system."
                )
                embed .color =0xFFA500
            else :
                embed =self .cog .create_branded_embed (
                f"{E.VERIFIED} Ticket System Reset Complete",
                f"The ticket system for **{self.guild.name}** has been completely reset!\n\n"
                f"**Statistics:**\n"
                f"• Deleted {deleted_channels} ticket channels\n"
                f"• Deleted {deleted_categories} category channels\n"
                f"• Cleared all ticket data from database\n\n"
                f"You can now use `ticket setup` to configure a new ticket system."
                )

            for item in self .children :
                item .disabled =True

            await interaction.edit_original_response(content=None, view=V2.from_view(embed, self))

        except Exception as e :
            logger .error ("TICKET",f"Critical error during ticket system reset: {e}")

            error_embed =self .cog .create_branded_embed (
            f"{E.ERROR} Reset Failed",
            f"A critical error occurred during the reset process:\n\n"
            f"**Error:** {str(e)}\n\n"
            f"The ticket system may be partially reset."
            )
            error_embed .color =0xFF0000

            for item in self .children :
                item .disabled =True

            try :
                await interaction.edit_original_response(content=None, view=V2.from_view(error_embed, self))
            except :
                pass

    @discord .ui .button (label ="Cancel",style =discord .ButtonStyle .secondary ,custom_id ="ticket_reset_cancel")
    async def cancel_reset (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        if interaction .user !=self .author :
            await interaction .response .send_message (view=V2.simple("Only the command author can cancel this action."),ephemeral =True )
            return

        embed =self .cog .create_branded_embed (
        f"{E.ERROR} Reset Cancelled",
        "The ticket system reset has been cancelled. No changes were made."
        )

        for item in self .children :
            item .disabled =True

        await interaction.response.edit_message(content=None, view=V2.from_view(embed, self))

class TicketCloseConfirmView(discord.ui.LayoutView):
    """Ephemeral confirmation card, then the "Ticket Closed" card."""

    def __init__(self, author: discord.Member, cog):
        super().__init__(timeout=60)
        self.author = author
        self.cog = cog

        confirm = discord.ui.Button(
            label="Confirm Close", style=discord.ButtonStyle.danger,
            emoji=E.CROSS, custom_id="ticket_close_confirm",
        )
        confirm.callback = self.confirm_close

        cancel = discord.ui.Button(
            label="Cancel", style=discord.ButtonStyle.secondary,
            custom_id="ticket_close_cancel",
        )
        cancel.callback = self.cancel_close

        self.add_item(V2.container(
            discord.ui.TextDisplay(f"## {E.LOCK} Close Ticket?"),
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            discord.ui.TextDisplay("Are you sure you want to close this ticket?"),
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            discord.ui.TextDisplay("-# Only you can see this"),
            discord.ui.ActionRow(confirm, cancel),
        ))

    async def confirm_close(self, interaction: discord.Interaction):
        if interaction.user != self.author:
            await interaction.response.send_message(
                view=V2.simple("Only the person who requested the closure can confirm."),
                ephemeral=True,
            )
            return

        await interaction.response.defer()

        try:
            ticket_info = await self.cog.get_ticket_info(interaction.channel.id)
            if not ticket_info:
                await interaction.followup.send(
                    view=V2.simple(f"{E.ERROR} Could not retrieve ticket information."),
                    ephemeral=True,
                )
                return

            # Closing claims the ticket first, so a second click cannot close it again.
            now = datetime.datetime.utcnow()
            async with aiosqlite.connect("db/tickets.db") as db:
                cursor = await db.execute(
                    """
                    UPDATE ticket_instances
                    SET status = 'closed', closer_id = ?, closed_at = ?, delete_at = ?
                    WHERE channel_id = ? AND status != 'closed'
                    """,
                    (
                        interaction.user.id,
                        now.isoformat(),
                        (now + datetime.timedelta(seconds=AUTO_DELETE_SECONDS)).isoformat(),
                        interaction.channel.id,
                    ),
                )
                await db.commit()

            self.stop()
            if cursor.rowcount != 1:
                await interaction.followup.send(view=V2.simple(CLOSED_TICKET), ephemeral=True)
                return

            transcript = None
            try:
                transcript = await self.cog.generate_transcript(interaction.channel)
            except Exception as e:
                logger.error("TICKET", f"Error generating transcript for closed ticket: {e}")

            await self.cog.log_ticket_event(interaction.guild.id, "Closed", {
                'creator_id': ticket_info['creator_id'],
                'closer_id': interaction.user.id,
                'transcript': transcript,
                'ticket_number': ticket_info['ticket_number'],
            })

            try:
                await self.cog.send_rating_dm(ticket_info['creator_id'], ticket_info, transcript)
            except Exception as e:
                logger.error("TICKET", f"Error sending rating DM: {e}")

            # -- where should the closed ticket live? --------------------------
            close_category = None
            try:
                async with aiosqlite.connect("db/tickets.db") as db:
                    async with db.execute(
                        "SELECT close_category_id FROM tickets WHERE guild_id = ?",
                        (interaction.guild.id,),
                    ) as cursor:
                        row = await cursor.fetchone()
                if row and row[0]:
                    close_category = interaction.guild.get_channel(row[0])
            except Exception as e:
                logger.error("TICKET", f"Error reading close category: {e}")

            number = ticket_info.get('ticket_number') or 0
            now = int(discord.utils.utcnow().timestamp())

            closed_card = V2.container(
                discord.ui.TextDisplay(f"## {E.LOCK} Ticket Closed"),
                discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
                discord.ui.TextDisplay(
                    f"{E.TICKET} **Ticket** · `#{number:06d}`\n"
                    f"{E.USER} **Closed by** · {interaction.user.mention}"
                ),
                discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
                discord.ui.TextDisplay(
                    f"This ticket will be deleted automatically in "
                    f"{AUTO_DELETE_SECONDS // 60} minutes."
                ),
                discord.ui.TextDisplay(
                    f"-# {interaction.guild.name} · {E.CLOCK} <t:{now}:f>"
                ),
            )

            # Replace the ephemeral confirmation with a quiet acknowledgement.
            try:
                await interaction.edit_original_response(
                    view=V2.simple(
                        f"{E.CHECK} Ticket closed. Moving it to the closed category…",
                        title=f"{E.LOCK} Closing Ticket",
                    )
                )
            except Exception:
                pass

            await interaction.channel.send(view=closed_card)

            # Lock the channel down so the conversation is preserved read-only.
            try:
                await interaction.channel.set_permissions(
                    interaction.guild.default_role, send_messages=False, view_channel=False
                )
                creator = interaction.guild.get_member(ticket_info['creator_id'])
                if creator:
                    await interaction.channel.set_permissions(
                        creator, send_messages=False, view_channel=True, read_message_history=True
                    )
            except Exception as e:
                logger.error("TICKET", f"Error locking closed ticket: {e}")

            if close_category:
                try:
                    await interaction.channel.edit(
                        category=close_category,
                        reason=f"Ticket closed by {interaction.user}",
                    )
                    # On its own, because Discord may refuse the rename for several minutes.
                    await _rename_channel(interaction.channel, f"closed-{number:06d}")
                except Exception as e:
                    logger.error("TICKET", f"Error moving ticket to close category: {e}")

        except Exception as e:
            logger.error("TICKET", f"Error closing ticket: {e}")
            try:
                await interaction.followup.send(
                    view=V2.simple(f"{E.ERROR} Something went wrong while closing this ticket."), ephemeral=True
                )
            except discord.HTTPException:
                pass

    async def cancel_close(self, interaction: discord.Interaction):
        if interaction.user != self.author:
            await interaction.response.send_message(
                view=V2.simple("Only the person who requested the closure can cancel."),
                ephemeral=True,
            )
            return

        await interaction.response.edit_message(
            view=V2.simple(
                "The ticket closure has been cancelled. The ticket remains open.",
                title=f"{E.CHECK} Closure Cancelled",
            )
        )

class TicketAuthorInfoView (discord .ui .View ):
    def __init__ (self ,author_id :int =0 ):
        super ().__init__ (timeout =None )
        self .author_id =author_id

    async def find_author (self ,interaction :discord .Interaction )->int :
        """After a restart: the log entry's transcript is named after the ticket number."""
        names =[attachment .filename for attachment in interaction .message .attachments ]
        for container in interaction .message .components :
            names +=[child .media .url for child in getattr (container ,'children',())if isinstance (child ,discord .FileComponent )]

        for name in names :
            match =re .search (r"ticket-(\d+)-transcript\.html",name )
            if match :
                async with aiosqlite .connect ("db/tickets.db")as db :
                    ticket =await _ticket_closed_near (
                    db ,interaction .message .created_at ,"guild_id = ? AND ticket_number = ?",(interaction .guild .id ,int (match .group (1 )))
                    )
                return ticket ['creator_id']if ticket else 0
        return 0

    @discord .ui .button (label ="Ticket Author Info",emoji =E.VERIFIED,style =discord .ButtonStyle .primary ,custom_id ="ticket_author_info")
    async def show_author_info (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        try :

            author_id =self .author_id or await self .find_author (interaction )

            try :
                user =await interaction .client .fetch_user (author_id )if author_id else None
            except discord .HTTPException :
                user =interaction .client .get_user (author_id )

            member =interaction .guild .get_member (author_id )if interaction .guild else None

            if not user :
                await interaction .response .send_message (
                view=V2.simple(f"{E.ERROR} Could not find user information."),
                ephemeral =True
                )
                return

            embed =discord .Embed (
            title ="🎫 Ticket Author Information",
            color =0x000000 ,
            timestamp =discord .utils .utcnow ()
            )

            embed .set_thumbnail (url =user .display_avatar .url )

            embed .add_field (name ="👤 Display Name",value =user .display_name ,inline =True )
            embed .add_field (name ="🏷️ Username",value =f"@{user.name}",inline =True )
            embed .add_field (name ="🆔 User ID",value =str (user .id ),inline =True )

            created_timestamp =int (user .created_at .timestamp ())
            embed .add_field (
            name ="📅 Registered On",
            value =f"<t:{created_timestamp}:F>\n<t:{created_timestamp}:R>",
            inline =True
            )

            if member :

                joined_timestamp =int (member .joined_at .timestamp ())
                embed .add_field (
                name ="📥 Joined Server",
                value =f"<t:{joined_timestamp}:F>\n<t:{joined_timestamp}:R>",
                inline =True
                )

                perms =member .guild_permissions
                key_perms =[]
                if perms .administrator :
                    key_perms .append ("Administrator")
                elif perms .manage_guild :
                    key_perms .append ("Manage Server")
                elif perms .manage_channels :
                    key_perms .append ("Manage Channels")
                elif perms .manage_messages :
                    key_perms .append ("Manage Messages")
                elif perms .kick_members :
                    key_perms .append ("Kick Members")
                elif perms .ban_members :
                    key_perms .append ("Ban Members")

                if not key_perms :
                    key_perms .append ("Regular Member")

                embed .add_field (
                name ="🔑 Key Permissions",
                value ="```\n"+"\n".join (key_perms [:5 ])+"\n```",
                inline =True
                )

                status_emoji ={
                discord .Status .online :"🟢",
                discord .Status .idle :"🟡",
                discord .Status .dnd :"🔴",
                discord .Status .offline :"⚫"
                }

                embed .add_field (
                name ="📊 Status",
                value =f"{status_emoji.get(member.status, '❓')} {str(member.status).title()}",
                inline =True
                )

                if member .roles [1 :]:
                    roles =sorted (member .roles [1 :],key =lambda r :r .position ,reverse =True )
                    role_list =[]
                    for role in roles [:15 ]:
                        role_list .append (f"• {role.name}")

                    if len (roles )>15 :
                        role_list .append (f"... +{len(roles) - 15} more roles")

                    roles_text ="```\n"+"\n".join (role_list )+"\n```"
                    embed .add_field (
                    name =f"🎭 Roles ({len(roles)})",
                    value =roles_text ,
                    inline =False
                    )
            else :
                embed .add_field (
                name =f"{E.WARN} Server Status",
                value ="User is not in this server",
                inline =False
                )

            embed .set_footer (
            text =interaction .client .user .name ,
            icon_url =interaction .client .user .avatar .url if interaction .client .user .avatar else None
            )

            await interaction.response.send_message(ephemeral=True, view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error ("TICKET",f"Error showing author info: {e}")
            if not interaction .response .is_done ():
                await interaction .response .send_message (
                view=V2.simple(f"{E.ERROR} An error occurred while fetching author information."),
                ephemeral =True
                )

async def setup (bot ):
    await bot .add_cog (AdvancedTicketSystem (bot ))
