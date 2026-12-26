import discord
from discord import app_commands
from discord .ext import commands
import aiohttp
import aiosqlite
import asyncio
import json
import re
import random
import math
from datetime import datetime ,timezone ,timedelta
from typing import Optional ,Dict ,List ,Tuple
from utils.emojis import E
from core.v2 import V2
try :
    from PIL import Image ,ImageDraw ,ImageFont ,ImageFilter ,ImageEnhance
    PIL_AVAILABLE =True
except ImportError :
    PIL_AVAILABLE =False
import io
import os
import logging

logger =logging .getLogger ('discord')

def utc_to_local (dt :datetime )->datetime :
    return dt .replace (tzinfo =timezone .utc )

def format_number (num :int )->str :
    return f"{num:,}"

def calculate_level_from_xp (xp :int )->int :
    if xp <0 :
        return 0
    return int (math .sqrt (xp /100 ))

def calculate_xp_for_level (level :int )->int :
    return level *level *100

def get_level_progress (xp :int )->tuple :
    current_level =calculate_level_from_xp (xp )
    current_level_xp =calculate_xp_for_level (current_level )
    next_level_xp =calculate_xp_for_level (current_level +1 )
    progress =xp -current_level_xp
    needed =next_level_xp -current_level_xp
    return current_level ,progress ,needed

def get_progress_bar (current :int ,total :int ,length :int =10 )->str :
    if total ==0 :
        return "▱"*length
    filled =int ((current /total )*length )
    return "▰"*filled +"▱"*(length -filled )

def validate_hex_color (color :str )->bool :
    if not color .startswith ('#'):
        return False
    return bool (re .match (r'^#(?:[0-9a-fA-F]{3}){1,2}$',color ))

def hex_to_int (hex_color :str )->int :
    try :
        digits =hex_color .lstrip ('#')
        if len (digits )==3 :
            digits =''.join (digit *2 for digit in digits )
        return int (digits ,16 )
    except (ValueError ,TypeError ,AttributeError ):
        return 0x000000

def is_image_url (url :str )->bool :
    return bool (re .match (r'^https?://[^\s/]+\.[^\s]+$',url ,re .IGNORECASE ))

def parse_target_id (target :str )->Optional [int ]:
    """Accept a raw ID, a role mention or a channel mention."""
    match =re .fullmatch (r'(?:<@&|<#)?(\d{15,20})>?',target .strip ())
    return int (match .group (1 ))if match else None

def load_avatar (avatar :Optional [bytes ],size :int ,square :bool =False ):
    """Avatar bytes as an image cut to shape. Raises if there is no usable avatar."""
    if not avatar :
        raise ValueError ("No avatar")
    image =Image .open (io .BytesIO (avatar )).convert ('RGBA').resize ((size ,size ))
    mask =Image .new ('L',(size ,size ),0 )
    shape =ImageDraw .Draw (mask )
    (shape .rectangle if square else shape .ellipse )((0 ,0 ,size ,size ),fill =255 )
    image .putalpha (mask )
    return image

class PlaceholdersView (discord .ui .View ):
    def __init__ (self ):
        super ().__init__ (timeout =60 )

    @discord .ui .button (label ="Show Placeholders",style =discord .ButtonStyle .secondary ,emoji ="📝")
    async def show_placeholders (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        embed =discord .Embed (
        title ="📝 Available Placeholders",
        description ="**You can use these placeholders in your level up message:**\n\n"
        "`{user}` - Mentions the user (@username)\n"
        "`{username}` - User's display name\n"
        "`{level}` - The new level reached\n"
        "`{server}` - Server name\n\n"
        "**Example:**\n"
        "`Congratulations {user}! You've reached level {level} in {server}!`",
        color =0x000000 ,
        timestamp =datetime .now (timezone .utc )
        )
        await interaction.response.send_message(ephemeral=True, view=V2.embed_to_v2(embed))

class LevelConfigModal (discord .ui .Modal ,title ="Leveling System Configuration"):
    def __init__ (self ,cog ,current_settings ):
        super ().__init__ ()

        self .cog =cog

        self .xp_per_message =discord .ui .TextInput (
        label ="XP per Message",
        placeholder ="Amount of XP per message (default: 20)",
        default =str (current_settings .get ('xp_per_message',20 )),
        required =True ,
        max_length =3
        )

        self .level_up_message =discord .ui .TextInput (
        label ="Level Up Message",
        placeholder ="Use {user}, {level}, {username}, {server} as placeholders",
        default =current_settings .get ('level_message','Congratulations {user}! You have reached level {level}!'),
        required =True ,
        style =discord .TextStyle .paragraph ,
        max_length =2000
        )

        current_color =current_settings .get ('embed_color','#000000')
        if isinstance (current_color ,int ):
            current_color =f"#{current_color:06x}"
        elif not isinstance (current_color ,str ):
            current_color ='#000000'

        if not current_color .startswith ('#'):
            current_color ='#000000'

        self .embed_color =discord .ui .TextInput (
        label ="Embed Color (Hex)",
        placeholder ="#FF0000",
        default =current_color ,
        required =True ,
        max_length =7
        )

        self .level_up_image =discord .ui .TextInput (
        label ="Level Up Image URL (Optional)",
        placeholder ="Direct image URL for level up embeds",
        default =current_settings .get ('level_image',''),
        required =False ,
        max_length =500
        )

        self .thumbnail_enabled =discord .ui .TextInput (
        label ="Show User Avatar Thumbnail (true/false)",
        placeholder ="true or false",
        default =str (current_settings .get ('thumbnail_enabled',True )).lower (),
        required =True ,
        max_length =5
        )

        self .add_item (self .xp_per_message )
        self .add_item (self .level_up_message )
        self .add_item (self .embed_color )
        self .add_item (self .level_up_image )
        self .add_item (self .thumbnail_enabled )

    async def on_submit (self ,interaction :discord .Interaction ):
        try :
            if not interaction or not hasattr (interaction ,'response'):
                logger .error ("Invalid interaction object in LevelConfigModal")
                return

            await interaction .response .defer (ephemeral =True )

            try :
                xp_value =int (self .xp_per_message .value )
                if xp_value <1 or xp_value >999 :
                    raise ValueError ("XP per message must be between 1 and 999")
            except ValueError as ve :
                logger .error (f"XP validation error: {ve}")
                await interaction .followup .send (view=V2.simple(f"{E.ERROR} Invalid XP per message value! Must be between 1 and 999."),ephemeral =True )
                return

            color_value =self .embed_color .value .strip ()
            if not color_value .startswith ('#'):
                color_value ='#'+color_value

            if not validate_hex_color (color_value ):
                await interaction .followup .send (view=V2.simple(f"{E.ERROR} Invalid hex color format! Use format like #FF0000"),ephemeral =True )
                return

            thumbnail_bool =self .thumbnail_enabled .value .lower ()in ['true','yes','1','on']

            try :
                embed_color_int =hex_to_int (color_value )
            except Exception as e :
                logger .error (f"Color conversion error: {e}")
                embed_color_int =0

            image_value =self .level_up_image .value .strip ()if self .level_up_image .value and self .level_up_image .value .strip ()else None

            if image_value and not is_image_url (image_value ):
                await interaction .followup .send (view=V2.simple(f"{E.ERROR} Invalid image URL! It must start with http:// or https://"),ephemeral =True )
                return

            try :
                async with aiosqlite .connect ("db/leveling.db")as db :

                    async with db .execute ("SELECT guild_id FROM leveling_settings WHERE guild_id = ?",(interaction .guild .id ,))as cursor :
                        exists =await cursor .fetchone ()

                    if exists :

                        await db .execute ("""
                            UPDATE leveling_settings
                            SET enabled = ?, xp_per_message = ?, level_message = ?, embed_color = ?,
                                level_image = ?, thumbnail_enabled = ?
                            WHERE guild_id = ?
                        """,(
                        1 ,
                        xp_value ,
                        self .level_up_message .value ,
                        embed_color_int ,
                        image_value ,
                        1 if thumbnail_bool else 0 ,
                        interaction .guild .id
                        ))
                        logger .info (f"Updated settings for guild {interaction.guild.id}")
                    else :

                        await db .execute ("""
                            INSERT INTO leveling_settings
                            (guild_id, enabled, xp_per_message, level_message, embed_color, level_image, thumbnail_enabled,
                             min_xp, max_xp, cooldown_seconds, dm_level_up, channel_id)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,(
                        interaction .guild .id ,
                        1 ,
                        xp_value ,
                        self .level_up_message .value ,
                        embed_color_int ,
                        image_value ,
                        1 if thumbnail_bool else 0 ,
                        15 ,
                        25 ,
                        60 ,
                        0 ,
                        None
                        ))
                        logger .info (f"Created new settings for guild {interaction.guild.id}")

                    await db .commit ()
                    self .cog .clear_cache (interaction .guild .id )
                    logger .info (f"Settings saved successfully for guild {interaction.guild.id}")

            except Exception as e :
                logger .error (f"Could not save leveling settings: {e}")
                await interaction .followup .send (view=V2.simple(f"{E.ERROR} Your settings could not be saved. Please try again."),ephemeral =True )
                return

            embed =discord .Embed (
            title =f"{E.VERIFIED} Leveling Configuration Updated",
            description =f"**XP per Message:** {xp_value}\n"
            f"**Level Up Message:** {self.level_up_message.value[:50]}{'...' if len(self.level_up_message.value) > 50 else ''}\n"
            f"**Embed Color:** {color_value}\n"
            f"**Level Up Image:** {'Set' if image_value else 'None'}\n"
            f"**Thumbnail Enabled:** {thumbnail_bool}",
            color =0x000000 ,
            timestamp =datetime .now (timezone .utc )
            )

            view =PlaceholdersView ()
            await interaction.followup.send(ephemeral=True, view=V2.from_view(embed, view))

        except Exception as e :
            logger .error (f"Critical error in LevelConfigModal: {e}")
            await interaction .followup .send (
            view=V2.simple(f"{E.ERROR} An unexpected error occurred: {str(e)}"),
            ephemeral =True
            )

class Leveling (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .message_cooldowns ={}
        self .last_level_cache ={}
        self .settings_cache ={}
        self .blacklist_cache ={}
        self .multiplier_cache ={}
        self .cache_version =0
        self .db_path ="db/leveling.db"

    def clear_cache (self ,guild_id :int ):
        """Forget what is cached for a guild. Call after every write to its settings."""
        self .cache_version +=1
        for cache in (self .settings_cache ,self .blacklist_cache ,self .multiplier_cache ):
            cache .pop (guild_id ,None )

    async def command_failed (self ,ctx ):
        """Tell the member, so a failed command never just goes silent."""
        try :
            await ctx .send (view=V2.simple(f"{E.ERROR} Something went wrong while running this command. Please try again later."))
        except discord .HTTPException :
            pass

    @commands .hybrid_group (name ="level",invoke_without_command =True ,description ="Leveling system")
    async def level (self ,ctx ):
        if ctx .invoked_subcommand is None :
            await ctx .send_help (ctx .command )

    async def cog_load (self ):
        try :
            await self .init_database ()

        except Exception as e :
            logger .error (f"Error loading Leveling cog: {e}")

    async def init_database (self ):
        try :
            async with aiosqlite .connect ("db/leveling.db")as db :

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS user_xp (
                        guild_id INTEGER,
                        user_id INTEGER,
                        xp INTEGER DEFAULT 0,
                        messages INTEGER DEFAULT 0,
                        last_message_time TEXT,
                        PRIMARY KEY (guild_id, user_id)
                    )
                """)

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS leveling_settings (
                        guild_id INTEGER PRIMARY KEY,
                        enabled INTEGER DEFAULT 0,
                        channel_id INTEGER,
                        level_message TEXT DEFAULT 'Congratulations {user}! You have reached level {level}!',
                        embed_color INTEGER DEFAULT 0,
                        level_image TEXT,
                        thumbnail_enabled INTEGER DEFAULT 1,
                        xp_per_message INTEGER DEFAULT 20,
                        min_xp INTEGER DEFAULT 15,
                        max_xp INTEGER DEFAULT 25,
                        cooldown_seconds INTEGER DEFAULT 60,
                        dm_level_up INTEGER DEFAULT 0
                    )
                """)

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS level_rewards (
                        guild_id INTEGER,
                        level INTEGER,
                        role_id INTEGER,
                        remove_previous INTEGER DEFAULT 0,
                        PRIMARY KEY (guild_id, level)
                    )
                """)

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS xp_multipliers (
                        guild_id INTEGER,
                        target_id INTEGER,
                        target_type TEXT,
                        multiplier REAL,
                        PRIMARY KEY (guild_id, target_id, target_type)
                    )
                """)

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS leveling_blacklist (
                        guild_id INTEGER,
                        target_id INTEGER,
                        target_type TEXT,
                        PRIMARY KEY (guild_id, target_id, target_type)
                    )
                """)

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS users (
                        guild_id INTEGER,
                        user_id INTEGER,
                        xp INTEGER DEFAULT 0,
                        level INTEGER DEFAULT 1,
                        PRIMARY KEY (guild_id, user_id)
                    )
                """)

                await db .execute ("""
                    CREATE TABLE IF NOT EXISTS level_roles (
                        guild_id INTEGER,
                        level INTEGER,
                        role_id INTEGER,
                        PRIMARY KEY (guild_id, level)
                    )
                """)

                async with db .cursor ()as cursor :

                    await cursor .execute ("PRAGMA table_info(leveling_blacklist)")
                    columns =[col [1 ]for col in await cursor .fetchall ()]
                    if "target_type"not in columns :
                        await cursor .execute ("ALTER TABLE leveling_blacklist ADD COLUMN target_type TEXT")
                        logger .info ("Added target_type column to leveling_blacklist table")

                await db .commit ()
        except Exception as e :
            logger .error (f"Database initialization error: {e}")

    async def get_guild_settings (self ,guild_id :int )->dict :
        if guild_id in self .settings_cache :
            return self .settings_cache [guild_id ]
        version =self .cache_version
        settings ,loaded =await self ._load_guild_settings (guild_id )
        if loaded and version ==self .cache_version :
            self .settings_cache [guild_id ]=settings
        return settings

    async def _load_guild_settings (self ,guild_id :int )->tuple :
        """Return (settings, whether they really came from the database)."""
        max_retries =5
        for attempt in range (max_retries ):
            try :
                async with aiosqlite .connect ("db/leveling.db")as db :
                    async with db .execute ("SELECT * FROM leveling_settings WHERE guild_id = ?",(guild_id ,))as cursor :
                        row =await cursor .fetchone ()

                    if not row :

                        async with aiosqlite .connect ("db/leveling.db")as db :
                            await db .execute ("INSERT OR IGNORE INTO leveling_settings (guild_id, enabled) VALUES (?, 0)",(guild_id ,))
                            await db .commit ()
                        return {
                        'enabled':False ,'channel_id':None ,
                        'level_message':'Congratulations {user}! You have reached level {level}!',
                        'embed_color':'#000000','level_image':None ,'thumbnail_enabled':True ,
                        'xp_per_message':20 ,'min_xp':15 ,'max_xp':25 ,'cooldown_seconds':60 ,
                        'dm_level_up':False
                        },True

                    embed_color =row [4 ]if len (row )>4 and row [4 ]is not None else 0
                    if isinstance (embed_color ,int ):
                        color_hex =f"#{embed_color:06x}"
                    else :
                        color_hex ='#000000'

                    return {
                    'enabled':bool (row [1 ])if len (row )>1 else False ,
                    'channel_id':row [2 ]if len (row )>2 else None ,
                    'level_message':row [3 ]if len (row )>3 else 'Congratulations {user}! You have reached level {level}!',
                    'embed_color':color_hex ,
                    'level_image':row [5 ]if len (row )>5 else None ,
                    'thumbnail_enabled':bool (row [6 ])if len (row )>6 else True ,
                    'xp_per_message':row [7 ]if len (row )>7 else 20 ,
                    'min_xp':row [8 ]if len (row )>8 else 15 ,
                    'max_xp':row [9 ]if len (row )>9 else 25 ,
                    'cooldown_seconds':row [10 ]if len (row )>10 else 60 ,
                    'dm_level_up':bool (row [11 ])if len (row )>11 else False
                    },True

            except aiosqlite .OperationalError as e :
                if attempt <max_retries -1 :
                    logger .warn (f"Database locked, retrying... (attempt {attempt + 1})")
                    await asyncio .sleep (0.1 *(attempt +1 ))
                    continue
                else :
                    logger .error (f"Database error after {max_retries} attempts: {e}")
                    break
            except Exception as e :
                logger .error (f"Error getting guild settings: {e}")
                break

        return {
        'enabled':False ,'channel_id':None ,
        'level_message':'Congratulations {user}! You have reached level {level}!',
        'embed_color':'#000000','level_image':None ,'thumbnail_enabled':True ,
        'xp_per_message':20 ,'min_xp':15 ,'max_xp':25 ,'cooldown_seconds':60 ,
        'dm_level_up':False
        },False

    async def is_blacklisted (self ,guild_id :int ,user_id :int ,channel_id :int )->bool :
        try :
            if guild_id not in self .blacklist_cache :
                version =self .cache_version
                async with aiosqlite .connect ("db/leveling.db")as db :
                    async with db .execute (
                    "SELECT target_id, target_type FROM leveling_blacklist WHERE guild_id = ?",
                    (guild_id ,)
                    )as cursor :
                        entries =set (await cursor .fetchall ())
                if version ==self .cache_version :
                    self .blacklist_cache [guild_id ]=entries
            else :
                entries =self .blacklist_cache [guild_id ]

            if not entries :
                return False
            if (channel_id ,'channel')in entries :
                return True

            guild =self .bot .get_guild (guild_id )
            member =guild .get_member (user_id )if guild else None
            return bool (member )and any ((role .id ,'role')in entries for role in member .roles )
        except Exception as e :
            logger .error (f"Error checking blacklist: {e}")
            return False

    async def get_xp_multiplier (self ,guild_id :int ,user_id :int ,channel_id :int )->float :
        try :
            if guild_id not in self .multiplier_cache :
                version =self .cache_version
                async with aiosqlite .connect ("db/leveling.db")as db :
                    async with db .execute (
                    "SELECT target_id, target_type, multiplier FROM xp_multipliers WHERE guild_id = ?",
                    (guild_id ,)
                    )as cursor :
                        multipliers ={(target_id ,target_type ):multiplier for target_id ,target_type ,multiplier in await cursor .fetchall ()}
                if version ==self .cache_version :
                    self .multiplier_cache [guild_id ]=multipliers
            else :
                multipliers =self .multiplier_cache [guild_id ]

            guild =self .bot .get_guild (guild_id )
            member =guild .get_member (user_id )if guild else None
            if not member or not multipliers :
                return 1.0

            total_multiplier =multipliers .get ((channel_id ,'channel'),1.0 )
            for role in member .roles :
                total_multiplier *=multipliers .get ((role .id ,'role'),1.0 )
            return total_multiplier
        except Exception as e :
            logger .error (f"Error getting XP multiplier: {e}")
            return 1.0

    @commands .Cog .listener ()
    async def on_message (self ,message ):
        if message .author .bot or not message .guild :
            return

        guild_id =message .guild .id
        user_id =message .author .id
        channel_id =message .channel .id

        cooldown_key =f"{guild_id}_{user_id}"
        now =datetime .now ()

        if cooldown_key in self .message_cooldowns :
            if now <self .message_cooldowns [cooldown_key ]:
                return

        try :
            settings =await self .get_guild_settings (guild_id )
            if not settings .get ('enabled',False ):
                return

            if await self .is_blacklisted (guild_id ,user_id ,channel_id ):
                return

            # Checked again: another message may have earned XP during the reads above.
            if now <self .message_cooldowns .get (cooldown_key ,now ):
                return
            cooldown_seconds =settings .get ('cooldown_seconds',60 )
            self .message_cooldowns [cooldown_key ]=now +timedelta (seconds =cooldown_seconds )
            if len (self .message_cooldowns )>10000 :
                self .message_cooldowns ={key :until for key ,until in self .message_cooldowns .items ()if until >now }

            base_xp =settings .get ('xp_per_message',20 )
            if base_xp is None :
                base_xp =20

            final_xp =base_xp

            multiplier =await self .get_xp_multiplier (guild_id ,user_id ,channel_id )
            if multiplier is None :
                multiplier =1.0

            final_xp =int (final_xp *multiplier )

            async with aiosqlite .connect ("db/leveling.db")as db :
                await db .execute ("""
                    INSERT INTO user_xp (guild_id, user_id, xp, messages, last_message_time)
                    VALUES (?, ?, ?, 1, ?)
                    ON CONFLICT (guild_id, user_id) DO UPDATE SET
                    xp = COALESCE(xp, 0) + excluded.xp,
                    messages = COALESCE(messages, 0) + 1,
                    last_message_time = excluded.last_message_time
                """,(guild_id ,user_id ,final_xp ,now .isoformat ()))
                async with db .execute (
                "SELECT xp FROM user_xp WHERE guild_id = ? AND user_id = ?",
                (guild_id ,user_id )
                )as cursor :
                    new_xp =(await cursor .fetchone ())[0 ]

                old_level =calculate_level_from_xp (new_xp -final_xp )
                new_level =calculate_level_from_xp (new_xp )
                await db .execute ("""
                    INSERT OR REPLACE INTO users (guild_id, user_id, xp, level)
                    VALUES (?, ?, ?, ?)
                """,(guild_id ,user_id ,new_xp ,new_level ))

                await db .commit ()

            if new_level >old_level :
                await self .handle_level_up (message ,new_level ,settings )

        except Exception as e :
            logger .error (f"Error handling message XP: {e}")

    async def handle_level_up (self ,message ,new_level ,settings ):
        # Rewards first: they must not depend on the announcement channel.
        await self .give_level_rewards (message .guild ,message .author ,new_level )

        try :

            channel_id =settings .get ('channel_id')
            channel =None

            if channel_id :
                channel =self .bot .get_channel (channel_id )

                if channel and not channel .permissions_for (message .guild .me ).send_messages :
                    logger .warn (f"No permission to send messages in configured level channel {channel_id}")
                    channel =None

            if not channel :
                if not channel_id :

                    channel =message .channel
                else :

                    logger .error (f"Configured level channel {channel_id} not found or not accessible")
                    return

            level_message =settings .get ('level_message','Congratulations {user}! You have reached level {level}!')
            level_message =level_message .replace ('{user}',message .author .mention )
            level_message =level_message .replace ('{level}',str (new_level ))
            level_message =level_message .replace ('{username}',message .author .display_name )
            level_message =level_message .replace ('{server}',message .guild .name )

            embed_color =settings .get ('embed_color','#000000')
            if isinstance (embed_color ,str ):
                embed_color =hex_to_int (embed_color )

            embed =discord .Embed (
            title ="🎉 Level Up!",
            description =level_message ,
            color =embed_color ,
            timestamp =datetime .now (timezone .utc )
            )

            if settings .get ('thumbnail_enabled',True ):
                embed .set_thumbnail (url =message .author .display_avatar .url )

            if settings .get ('level_image'):
                embed .set_image (url =settings ['level_image'])

            embed .set_footer (text =f"Level {new_level} • {message.guild.name}")

            try :
                await channel.send(view=V2.embed_to_v2(embed))
                logger .info (f"Level up message sent for {message.author} (Level {new_level}) in channel {channel.id}")
            except discord .Forbidden :
                logger .error (f"No permission to send level up message in channel {channel.id}")
            except discord .NotFound :
                logger .error (f"Level up channel {channel.id} not found")
            except discord .HTTPException as e :
                logger .error (f"Error sending level up message: {e}")
                if embed .image :
                    # An image Discord refuses must not cost the member the announcement.
                    embed .set_image (url =None )
                    await channel.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error (f"Error handling level up: {e}")

    async def give_level_rewards (self ,guild ,member ,level ):
        try :
            async with aiosqlite .connect ("db/leveling.db")as db :
                async with db .execute (
                "SELECT level, role_id, remove_previous FROM level_rewards WHERE guild_id = ? AND level <= ? ORDER BY level DESC",
                (guild .id ,level )
                )as cursor :
                    rewards =await cursor .fetchall ()

            # The highest earned reward with "remove previous" replaces everything below it.
            keep_from =next ((reward_level for reward_level ,_ ,remove_previous in rewards if remove_previous ),0 )
            keep ={role_id for reward_level ,role_id ,_ in rewards if reward_level >=keep_from }
            drop ={role_id for reward_level ,role_id ,_ in rewards if reward_level <keep_from }-keep
            owned ={role .id for role in member .roles }
            changes =[(member .add_roles ,role_id ,f"Level {level} reward")for _ ,role_id ,_ in rewards if role_id in keep -owned ]
            changes +=[(member .remove_roles ,role_id ,f"Upgraded to level {level}")for role_id in drop &owned ]

            for change ,role_id ,reason in changes :
                role =guild .get_role (role_id )
                if not role :
                    continue
                try :
                    await change (role ,reason =reason )
                except discord .HTTPException as e :
                    logger .error (f"Could not update level role {role_id} for {member.id} in guild {guild.id}: {e}")

        except Exception as e :
            logger .error (f"Error giving level rewards: {e}")

    async def get_user_data (self ,guild_id :int ,user_id :int )->tuple :
        try :
            async with aiosqlite .connect ("db/leveling.db")as db :
                async with db .execute (
                "SELECT xp, messages FROM user_xp WHERE guild_id = ? AND user_id = ?",
                (guild_id ,user_id )
                )as cursor :
                    row =await cursor .fetchone ()
                    if row :
                        xp ,messages =row
                        level =calculate_level_from_xp (xp if xp is not None else 0 )
                        return xp if xp is not None else 0 ,level ,messages if messages is not None else 0
                    return 0 ,0 ,0
        except Exception as e :
            logger .error (f"Error getting user data: {e}")
            return 0 ,0 ,0

    async def get_user_rank (self ,guild_id :int ,user_id :int )->int :
        try :
            async with aiosqlite .connect ("db/leveling.db")as db :
                async with db .execute (
                "SELECT COUNT(*) + 1 FROM user_xp WHERE guild_id = ? AND xp > COALESCE((SELECT xp FROM user_xp WHERE guild_id = ? AND user_id = ?), 0)",
                (guild_id ,guild_id ,user_id )
                )as cursor :
                    rank =(await cursor .fetchone ())[0 ]
                    return rank
        except Exception as e :
            logger .error (f"Error getting user rank: {e}")
            return 1

    def create_simple_rank_card (self ,member ,xp ,level ,rank ,messages ):
        try :
            current_level ,progress ,needed =get_level_progress (xp )
            progress_bar =get_progress_bar (progress ,needed ,20 )

            rank_text =f"""
┌─────────────────────────────────────────┐
│ 🎮 RANK CARD - {member.display_name[:20]}
├─────────────────────────────────────────┤
│ 📊 Rank: #{rank:,}
│ ⭐ Level: {level:,}
│ 💬 Messages: {messages:,}
│ 🎯 XP: {xp:,}
├─────────────────────────────────────────┤
│ Progress to Level {level + 1}:
│ {progress_bar}
│ {progress:,} / {needed:,} XP
└─────────────────────────────────────────┘
            """
            return rank_text .strip ()
        except Exception as e :
            logger .error (f"Error creating simple rank card: {e}")
            return f"**{member.display_name}** - Level {level} - Rank #{rank}"

    async def create_rank_card (self ,member ,guild_id ):
        try :
            xp ,level ,messages =await self .get_user_data (guild_id ,member .id )
            rank =await self .get_user_rank (guild_id ,member .id )

            if PIL_AVAILABLE :
                try :

                    design_number =random .randint (1 ,7 )
                    avatar =await self .fetch_avatar (member )
                    # Drawing takes long enough to stall the bot, so it runs in a thread.
                    return await asyncio .to_thread (self .create_rank_card_design ,member ,avatar ,xp ,level ,rank ,messages ,design_number )

                except Exception as e :
                    logger .error (f"PIL error, falling back to text: {e}")

                    return self .create_simple_rank_card (member ,xp ,level ,rank ,messages )
            else :

                logger .warn ("PIL not available, using text-based rank card")
                return self .create_simple_rank_card (member ,xp ,level ,rank ,messages )

        except Exception as e :
            logger .error (f"Error creating rank card: {e}")
            return None

    async def fetch_avatar (self ,member )->Optional [bytes ]:
        try :
            asset =member .display_avatar .replace (size =256 ,format ="png")
            return await asyncio .wait_for (asset .read (),timeout =10 )
        except (discord .DiscordException ,aiohttp .ClientError ,asyncio .TimeoutError )as e :
            logger .warning (f"Could not download the avatar of {member.id}: {e}")
            return None

    def create_rank_card_design (self ,member ,avatar ,xp ,level ,rank ,messages ,design_number ):
        current_level ,progress ,needed =get_level_progress (xp )
        width ,height =900 ,300

        try :
            font_large =ImageFont .truetype ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",28 )
            font_medium =ImageFont .truetype ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",20 )
            font_small =ImageFont .truetype ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",16 )
        except (OSError ,IOError ):
            font_large =ImageFont .load_default (28 )
            font_medium =ImageFont .load_default (20 )
            font_small =ImageFont .load_default (16 )

        if design_number ==1 :
            return self .create_classic_design (member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )
        elif design_number ==2 :
            return self .create_neon_design (member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )
        elif design_number ==3 :
            return self .create_space_design (member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )
        elif design_number ==4 :
            return self .create_minimal_design (member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )
        elif design_number ==5 :
            return self .create_gaming_design (member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )
        elif design_number ==6 :
            return self .create_elegant_design (member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )
        else :
            return self .create_cyberpunk_design (member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )

    def create_classic_design (self ,member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        img =Image .new ('RGB',(width ,height ),(32 ,34 ,37 ))
        draw =ImageDraw .Draw (img )

        color_schemes =[
        [(45 ,52 ,54 ),(99 ,110 ,114 )],
        [(74 ,144 ,226 ),(80 ,227 ,194 )],
        [(245 ,166 ,35 ),(242 ,112 ,156 )],
        [(165 ,94 ,234 ),(74 ,144 ,226 )],
        [(255 ,118 ,117 ),(255 ,204 ,128 )],
        [(18 ,194 ,233 ),(196 ,113 ,237 )],
        ]

        scheme =color_schemes [level %len (color_schemes )]

        for x in range (width ):
            # The panel drawn below hides the middle, so only the border needs colour.
            rows =range (height )if x <35 or x >=width -35 else (*range (35 ),*range (height -35 ,height ))
            for y in rows :
                factor_x =x /width
                factor_y =y /height
                factor =(factor_x +factor_y )/2

                r =int (scheme [0 ][0 ]+(scheme [1 ][0 ]-scheme [0 ][0 ])*factor )
                g =int (scheme [0 ][1 ]+(scheme [1 ][1 ]-scheme [0 ][1 ])*factor )
                b =int (scheme [0 ][2 ]+(scheme [1 ][2 ]-scheme [0 ][2 ])*factor )
                draw .point ((x ,y ),fill =(r ,g ,b ))

        draw .rounded_rectangle ((15 ,15 ,width -15 ,height -15 ),radius =20 ,fill =(0 ,0 ,0 ,100 ))
        draw .rounded_rectangle ((15 ,15 ,width -15 ,height -15 ),radius =20 ,outline =(255 ,255 ,255 ,50 ),width =2 )

        self .add_avatar_and_content_classic (draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )

        img_bytes =io .BytesIO ()
        img .save (img_bytes ,format ='PNG')
        img_bytes .seek (0 )
        img .close ()
        return img_bytes

    def create_neon_design (self ,member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        img =Image .new ('RGB',(width ,height ),(10 ,10 ,25 ))
        draw =ImageDraw .Draw (img )

        grid_color =(0 ,255 ,255 ,30 )
        for x in range (0 ,width ,50 ):
            draw .line ([(x ,0 ),(x ,height )],fill =grid_color ,width =1 )
        for y in range (0 ,height ,50 ):
            draw .line ([(0 ,y ),(width ,y )],fill =grid_color ,width =1 )

        for i in range (5 ):
            draw .rounded_rectangle ((15 -i ,15 -i ,width -15 +i ,height -15 +i ),radius =20 +i ,outline =(0 ,255 ,255 ,50 -i *10 ),width =1 )

        draw .rounded_rectangle ((20 ,20 ,width -20 ,height -20 ),radius =15 ,fill =(5 ,5 ,20 ))

        self .add_avatar_and_content_neon (draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )

        img_bytes =io .BytesIO ()
        img .save (img_bytes ,format ='PNG')
        img_bytes .seek (0 )
        img .close ()
        return img_bytes

    def create_space_design (self ,member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        img =Image .new ('RGB',(width ,height ),(5 ,5 ,20 ))
        draw =ImageDraw .Draw (img )

        for i in range (100 ):
            x =random .randint (0 ,width )
            y =random .randint (0 ,height )
            size =random .randint (1 ,3 )
            brightness =random .randint (150 ,255 )
            draw .ellipse ((x ,y ,x +size ,y +size ),fill =(brightness ,brightness ,brightness ))

        for x in range (0 ,width ,20 ):
            for y in range (0 ,height ,20 ):
                if random .random ()<0.3 :
                    color_r =random .randint (50 ,150 )
                    color_g =random .randint (0 ,100 )
                    color_b =random .randint (100 ,200 )
                    draw .ellipse ((x ,y ,x +30 ,y +30 ),fill =(color_r ,color_g ,color_b ,30 ))

        draw .rounded_rectangle ((20 ,20 ,width -20 ,height -20 ),radius =15 ,fill =(0 ,0 ,0 ,150 ))

        self .add_avatar_and_content_space (draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )

        img_bytes =io .BytesIO ()
        img .save (img_bytes ,format ='PNG')
        img_bytes .seek (0 )
        img .close ()
        return img_bytes

    def create_minimal_design (self ,member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        img =Image .new ('RGB',(width ,height ),(248 ,249 ,250 ))
        draw =ImageDraw .Draw (img )

        draw .rounded_rectangle ((10 ,10 ,width -10 ,height -10 ),radius =15 ,outline =(220 ,220 ,220 ),width =2 ,fill =(255 ,255 ,255 ))

        draw .rounded_rectangle ((12 ,12 ,width -8 ,height -8 ),radius =15 ,outline =(240 ,240 ,240 ),width =1 )

        self .add_avatar_and_content_minimal (draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )

        img_bytes =io .BytesIO ()
        img .save (img_bytes ,format ='PNG')
        img_bytes .seek (0 )
        img .close ()
        return img_bytes

    def create_gaming_design (self ,member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        img =Image .new ('RGB',(width ,height ),(20 ,20 ,20 ))
        draw =ImageDraw .Draw (img )

        colors =[(255 ,0 ,0 ),(255 ,127 ,0 ),(255 ,255 ,0 ),(0 ,255 ,0 ),(0 ,0 ,255 ),(139 ,0 ,255 )]
        for i ,color in enumerate (colors ):
            offset =i *2
            draw .rounded_rectangle ((10 +offset ,10 +offset ,width -10 -offset ,height -10 -offset ),
            radius =20 -offset ,outline =color ,width =2 )

        draw .rounded_rectangle ((25 ,25 ,width -25 ,height -25 ),radius =10 ,fill =(15 ,15 ,15 ))

        self .add_avatar_and_content_gaming (draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small )

        img_bytes =io .BytesIO ()
        img .save (img_bytes ,format ='PNG')
        img_bytes .seek (0 )
        img .close ()
        return img_bytes

    def create_elegant_design (self ,member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        img =Image .new ('RGB',(width ,height ),(25 ,25 ,25 ))
        draw =ImageDraw .Draw (img )

        for i in range (10 ):
            alpha =255 -(i *25 )
            color =(255 ,215 ,0 ,alpha )
            draw .rounded_rectangle ((5 +i ,5 +i ,width -5 -i ,height -5 -i ),radius =20 +i ,outline =color ,width =1 )

        draw .rounded_rectangle ((20 ,20 ,width -20 ,height -20 ),radius =15 ,fill =(35 ,35 ,35 ))

        self .add_avatar_and_content_elegant (draw ,member ,avatar ,xp ,progress ,needed ,messages ,level ,rank ,width ,height ,font_large ,font_medium ,font_small )

        img_bytes =io .BytesIO ()
        img .save (img_bytes ,format ='PNG')
        img_bytes .seek (0 )
        img .close ()
        return img_bytes

    def create_cyberpunk_design (self ,member ,avatar ,xp ,level ,rank ,messages ,current_level ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        img =Image .new ('RGB',(width ,height ),(15 ,15 ,15 ))
        draw =ImageDraw .Draw (img )

        line_color =(75 ,0 ,130 )
        for i in range (20 ):
            y =int (height /20 *i )
            draw .line ((0 ,y ,width ,y ),fill =line_color ,width =1 )

        panel_color =(25 ,25 ,25 )
        draw .rounded_rectangle ((20 ,20 ,width -20 ,height -20 ),radius =15 ,fill =panel_color )

        self .add_avatar_and_content_cyberpunk (draw ,member ,avatar ,xp ,progress ,needed ,messages ,level ,rank ,width ,height ,font_large ,font_medium ,font_small )

        img_bytes =io .BytesIO ()
        img .save (img_bytes ,format ='PNG')
        img_bytes .seek (0 )
        img .close ()
        return img_bytes

    def add_avatar_and_content_classic (self ,draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):

        avatar_size =120
        avatar_x ,avatar_y =30 ,90

        try :
            avatar_img =load_avatar (avatar ,avatar_size )
            draw .ellipse ((avatar_x -3 ,avatar_y -3 ,avatar_x +avatar_size +3 ,avatar_y +avatar_size +3 ),fill =(255 ,255 ,255 ))
            draw ._image .paste (avatar_img ,(avatar_x ,avatar_y ),avatar_img )
        except Exception as e :
            draw .ellipse ((avatar_x -3 ,avatar_y -3 ,avatar_x +avatar_size +3 ,avatar_y +avatar_size +3 ),fill =(255 ,255 ,255 ))
            draw .ellipse ((avatar_x ,avatar_y ,avatar_x +avatar_size ,avatar_y +avatar_size ),fill =(64 ,68 ,75 ))
            draw .text ((avatar_x +avatar_size //2 -20 ,avatar_y +avatar_size //2 -20 ),member .display_name [:1 ].upper (),font =font_large ,fill =(255 ,255 ,255 ))

        info_x =180
        username =member .display_name [:18 ]

        draw .text ((info_x +2 ,42 ),username ,font =font_large ,fill =(0 ,0 ,0 ))
        draw .text ((info_x ,40 ),username ,font =font_large ,fill =(255 ,255 ,255 ))

        draw .text ((info_x +2 ,82 ),f"Level {level}",font =font_medium ,fill =(0 ,0 ,0 ))
        draw .text ((info_x ,80 ),f"Level {level}",font =font_medium ,fill =(255 ,215 ,0 ))

        draw .text ((info_x +2 ,112 ),f"Rank #{rank}",font =font_medium ,fill =(0 ,0 ,0 ))
        draw .text ((info_x ,110 ),f"Rank #{rank}",font =font_medium ,fill =(135 ,206 ,250 ))

        bar_x ,bar_y =info_x ,150
        bar_width ,bar_height =500 ,25

        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =12 ,fill =(32 ,34 ,37 ))
        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =12 ,outline =(128 ,128 ,128 ),width =1 )

        if needed >0 :
            progress_width =int ((progress /needed )*bar_width )
            if progress_width >0 :
                for i in range (progress_width ):
                    factor =i /progress_width if progress_width >0 else 0
                    r =int (100 +(255 -100 )*factor )
                    g =int (150 +(105 -150 )*factor )
                    b =int (255 -50 *factor )
                    draw .line ([(bar_x +i ,bar_y +2 ),(bar_x +i ,bar_y +bar_height -2 )],fill =(r ,g ,b ))

        xp_text =f"{progress:,} / {needed:,} XP"
        text_bbox =draw .textbbox ((0 ,0 ),xp_text ,font =font_small )
        text_width =text_bbox [2 ]-text_bbox [0 ]
        text_x =bar_x +(bar_width -text_width )//2
        draw .text ((text_x +1 ,bar_y +6 ),xp_text ,font =font_small ,fill =(0 ,0 ,0 ))
        draw .text ((text_x ,bar_y +5 ),xp_text ,font =font_small ,fill =(255 ,255 ,255 ))

        stats_x =720
        draw .text ((stats_x +1 ,81 ),f"Messages",font =font_small ,fill =(0 ,0 ,0 ))
        draw .text ((stats_x ,80 ),f"Messages",font =font_small ,fill =(255 ,255 ,255 ))
        draw .text ((stats_x +1 ,101 ),f"{messages:,}",font =font_medium ,fill =(0 ,0 ,0 ))
        draw .text ((stats_x ,100 ),f"{messages:,}",font =font_medium ,fill =(0 ,255 ,127 ))

        draw .text ((stats_x +1 ,131 ),f"Total XP",font =font_small ,fill =(0 ,0 ,0 ))
        draw .text ((stats_x ,130 ),f"Total XP",font =font_small ,fill =(255 ,255 ,255 ))
        draw .text ((stats_x +1 ,151 ),f"{xp:,}",font =font_medium ,fill =(0 ,0 ,0 ))
        draw .text ((stats_x ,150 ),f"{xp:,}",font =font_medium ,fill =(255 ,165 ,0 ))

        percentage =(progress /needed *100 )if needed >0 else 100
        draw .text ((stats_x +1 ,181 ),f"Progress",font =font_small ,fill =(0 ,0 ,0 ))
        draw .text ((stats_x ,180 ),f"Progress",font =font_small ,fill =(255 ,255 ,255 ))
        draw .text ((stats_x +1 ,201 ),f"{percentage:.1f}%",font =font_medium ,fill =(0 ,0 ,0 ))
        draw .text ((stats_x ,200 ),f"{percentage:.1f}%",font =font_medium ,fill =(255 ,105 ,180 ))

        if level >=10 :
            sparkle_positions =[(50 ,50 ),(850 ,50 ),(50 ,250 ),(850 ,250 )]
            for x ,y in sparkle_positions :
                draw .polygon ([(x ,y -7 ),(x +2 ,y -2 ),(x +7 ,y ),(x +2 ,y +2 ),(x ,y +7 ),(x -2 ,y +2 ),(x -7 ,y ),(x -2 ,y -2 )],fill =(255 ,255 ,255 ))

    def add_avatar_and_content_neon (self ,draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        avatar_size =100
        avatar_x ,avatar_y =40 ,100

        for i in range (3 ):
            draw .ellipse ((avatar_x -5 -i ,avatar_y -5 -i ,avatar_x +avatar_size +5 +i ,avatar_y +avatar_size +5 +i ),outline =(0 ,255 ,255 ),width =1 )

        try :
            avatar_img =load_avatar (avatar ,avatar_size )
            draw ._image .paste (avatar_img ,(avatar_x ,avatar_y ),avatar_img )
        except Exception as e :
            draw .ellipse ((avatar_x ,avatar_y ,avatar_x +avatar_size ,avatar_y +avatar_size ),fill =(0 ,50 ,50 ))
            draw .text ((avatar_x +avatar_size //2 -15 ,avatar_y +avatar_size //2 -15 ),member .display_name [:1 ].upper (),font =font_medium ,fill =(0 ,255 ,255 ))

        info_x =170
        username =member .display_name [:15 ]

        for offset in [(2 ,2 ),(1 ,1 ),(0 ,0 )]:
            color =(0 ,255 ,255 )if offset ==(0 ,0 )else (0 ,100 ,100 )
            draw .text ((info_x +offset [0 ],50 +offset [1 ]),username ,font =font_large ,fill =color )
            draw .text ((info_x +offset [0 ],85 +offset [1 ]),f"Level {level}",font =font_medium ,fill =color )
            draw .text ((info_x +offset [0 ],115 +offset [1 ]),f"Rank #{rank}",font =font_medium ,fill =color )

        bar_x ,bar_y =info_x ,160
        bar_width ,bar_height =480 ,20

        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =10 ,fill =(0 ,20 ,20 ))
        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =10 ,outline =(0 ,255 ,255 ),width =2 )

        if needed >0 :
            progress_width =int ((progress /needed )*bar_width )
            if progress_width >=4 :
                draw .rounded_rectangle ((bar_x +2 ,bar_y +2 ,bar_x +progress_width -2 ,bar_y +bar_height -2 ),radius =8 ,fill =(0 ,255 ,255 ))

        xp_text =f"{progress:,} / {needed:,} XP"
        text_bbox =draw .textbbox ((0 ,0 ),xp_text ,font =font_small )
        text_width =text_bbox [2 ]-text_bbox [0 ]
        text_x =bar_x +(bar_width -text_width )//2
        draw .text ((text_x ,bar_y +2 ),xp_text ,font =font_small ,fill =(255 ,255 ,255 ))

        stats_x =700
        stats_y =80
        draw .text ((stats_x ,stats_y ),f"Messages: {messages:,}",font =font_small ,fill =(0 ,255 ,255 ))
        draw .text ((stats_x ,stats_y +25 ),f"Total XP: {xp:,}",font =font_small ,fill =(0 ,255 ,255 ))

        percentage =(progress /needed *100 )if needed >0 else 100
        draw .text ((stats_x ,stats_y +50 ),f"Progress: {percentage:.1f}%",font =font_small ,fill =(0 ,255 ,255 ))

    def add_avatar_and_content_space (self ,draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        avatar_size =110
        avatar_x ,avatar_y =35 ,95

        for i in range (5 ):
            alpha =100 -(i *20 )
            draw .ellipse ((avatar_x -5 -i ,avatar_y -5 -i ,avatar_x +avatar_size +5 +i ,avatar_y +avatar_size +5 +i ),
            outline =(100 ,150 ,255 ,alpha ),width =1 )

        try :
            avatar_img =load_avatar (avatar ,avatar_size )
            draw ._image .paste (avatar_img ,(avatar_x ,avatar_y ),avatar_img )
        except Exception as e :
            draw .ellipse ((avatar_x ,avatar_y ,avatar_x +avatar_size ,avatar_y +avatar_size ),fill =(20 ,30 ,60 ))
            draw .text ((avatar_x +avatar_size //2 -15 ,avatar_y +avatar_size //2 -15 ),member .display_name [:1 ].upper (),font =font_medium ,fill =(255 ,255 ,255 ))

        info_x =175
        username =member .display_name [:16 ]

        draw .text ((info_x ,45 ),username ,font =font_large ,fill =(255 ,255 ,255 ))
        draw .text ((info_x ,80 ),f"Level {level}",font =font_medium ,fill =(255 ,215 ,0 ))
        draw .text ((info_x ,110 ),f"Rank #{rank}",font =font_medium ,fill =(100 ,200 ,255 ))

        bar_x ,bar_y =info_x ,155
        bar_width ,bar_height =490 ,22

        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =11 ,fill =(10 ,10 ,30 ))
        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =11 ,outline =(100 ,150 ,255 ),width =1 )

        if needed >0 :
            progress_width =int ((progress /needed )*bar_width )
            if progress_width >0 :

                for i in range (progress_width ):
                    factor =i /progress_width if progress_width >0 else 0
                    r =int (50 +(200 *factor ))
                    g =int (100 +(150 *factor ))
                    b =255
                    draw .line ([(bar_x +i ,bar_y +2 ),(bar_x +i ,bar_y +bar_height -2 )],fill =(r ,g ,b ))

        xp_text =f"{progress:,} / {needed:,} XP"
        text_bbox =draw .textbbox ((0 ,0 ),xp_text ,font =font_small )
        text_width =text_bbox [2 ]-text_bbox [0 ]
        text_x =bar_x +(bar_width -text_width )//2
        draw .text ((text_x ,bar_y +3 ),xp_text ,font =font_small ,fill =(255 ,255 ,255 ))

        stats_x =720
        draw .text ((stats_x ,85 ),f"Messages",font =font_small ,fill =(200 ,200 ,255 ))
        draw .text ((stats_x ,105 ),f"{messages:,}",font =font_medium ,fill =(255 ,255 ,255 ))
        draw .text ((stats_x ,135 ),f"Total XP",font =font_small ,fill =(200 ,200 ,255 ))
        draw .text ((stats_x ,155 ),f"{xp:,}",font =font_medium ,fill =(255 ,215 ,0 ))

        percentage =(progress /needed *100 )if needed >0 else 100
        draw .text ((stats_x ,185 ),f"Progress: {percentage:.1f}%",font =font_small ,fill =(100 ,200 ,255 ))

    def add_avatar_and_content_minimal (self ,draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        avatar_size =100
        avatar_x ,avatar_y =40 ,100

        draw .ellipse ((avatar_x -2 ,avatar_y -2 ,avatar_x +avatar_size +2 ,avatar_y +avatar_size +2 ),outline =(200 ,200 ,200 ),width =2 )

        try :
            avatar_img =load_avatar (avatar ,avatar_size )
            draw ._image .paste (avatar_img ,(avatar_x ,avatar_y ),avatar_img )
        except Exception as e :
            draw .ellipse ((avatar_x ,avatar_y ,avatar_x +avatar_size ,avatar_y +avatar_size ),fill =(240 ,240 ,240 ))
            draw .text ((avatar_x +avatar_size //2 -15 ,avatar_y +avatar_size //2 -15 ),member .display_name [:1 ].upper (),font =font_medium ,fill =(100 ,100 ,100 ))

        info_x =170
        username =member .display_name [:18 ]

        draw .text ((info_x ,50 ),username ,font =font_large ,fill =(50 ,50 ,50 ))
        draw .text ((info_x ,85 ),f"Level {level}",font =font_medium ,fill =(100 ,100 ,100 ))
        draw .text ((info_x ,115 ),f"Rank #{rank}",font =font_medium ,fill =(150 ,150 ,150 ))

        bar_x ,bar_y =info_x ,160
        bar_width ,bar_height =480 ,18

        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =9 ,fill =(240 ,240 ,240 ))
        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =9 ,outline =(200 ,200 ,200 ),width =1 )

        if needed >0 :
            progress_width =int ((progress /needed )*bar_width )
            if progress_width >=4 :
                draw .rounded_rectangle ((bar_x +2 ,bar_y +2 ,bar_x +progress_width -2 ,bar_y +bar_height -2 ),radius =7 ,fill =(220 ,220 ,220 ))

        xp_text =f"{progress:,} / {needed:,} XP"
        text_bbox =draw .textbbox ((0 ,0 ),xp_text ,font =font_small )
        text_width =text_bbox [2 ]-text_bbox [0 ]
        text_x =bar_x +(bar_width -text_width )//2
        draw .text ((text_x ,bar_y +2 ),xp_text ,font =font_small ,fill =(100 ,100 ,100 ))

        stats_x =700
        draw .text ((stats_x ,85 ),f"Messages: {messages:,}",font =font_small ,fill =(120 ,120 ,120 ))
        draw .text ((stats_x ,115 ),f"Total XP: {xp:,}",font =font_small ,fill =(120 ,120 ,120 ))

        percentage =(progress /needed *100 )if needed >0 else 100
        draw .text ((stats_x ,145 ),f"Progress: {percentage:.1f}%",font =font_small ,fill =(120 ,120 ,120 ))

    def add_avatar_and_content_gaming (self ,draw ,member ,avatar ,level ,rank ,messages ,xp ,progress ,needed ,width ,height ,font_large ,font_medium ,font_small ):
        avatar_size =110
        avatar_x ,avatar_y =35 ,95

        colors =[(255 ,0 ,0 ),(0 ,255 ,0 ),(0 ,0 ,255 )]
        for i ,color in enumerate (colors ):
            offset =i *2
            draw .ellipse ((avatar_x -5 -offset ,avatar_y -5 -offset ,avatar_x +avatar_size +5 +offset ,avatar_y +avatar_size +5 +offset ),outline =color ,width =1 )

        try :
            avatar_img =load_avatar (avatar ,avatar_size )
            draw ._image .paste (avatar_img ,(avatar_x ,avatar_y ),avatar_img )
        except Exception as e :
            draw .ellipse ((avatar_x ,avatar_y ,avatar_x +avatar_size ,avatar_y +avatar_size ),fill =(30 ,30 ,30 ))
            draw .text ((avatar_x +avatar_size //2 -15 ,avatar_y +avatar_size //2 -15 ),member .display_name [:1 ].upper (),font =font_medium ,fill =(200 ,200 ,200 ))

        info_x =175
        username =member .display_name [:16 ]

        draw .text ((info_x ,45 ),username ,font =font_large ,fill =(200 ,200 ,200 ))
        draw .text ((info_x ,80 ),f"Level {level}",font =font_medium ,fill =(150 ,150 ,150 ))
        draw .text ((info_x ,110 ),f"Rank #{rank}",font =font_medium ,fill =(100 ,100 ,100 ))

        bar_x ,bar_y =info_x ,155
        bar_width ,bar_height =490 ,22

        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =11 ,fill =(30 ,30 ,30 ))
        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =11 ,outline =(80 ,80 ,80 ),width =1 )

        if needed >0 :
            progress_width =int ((progress /needed )*bar_width )
            if progress_width >0 :

                for i in range (progress_width ):
                    factor =i /progress_width if progress_width >0 else 0
                    r =int (50 +(150 *factor ))
                    g =int (100 +(100 *factor ))
                    b =200
                    draw .line ([(bar_x +i ,bar_y +2 ),(bar_x +i ,bar_y +bar_height -2 )],fill =(r ,g ,b ))

        xp_text =f"{progress:,} / {needed:,} XP"
        text_bbox =draw .textbbox ((0 ,0 ),xp_text ,font =font_small )
        text_width =text_bbox [2 ]-text_bbox [0 ]
        text_x =bar_x +(bar_width -text_width )//2
        draw .text ((text_x ,bar_y +3 ),xp_text ,font =font_small ,fill =(200 ,200 ,200 ))

        stats_x =720
        draw .text ((stats_x ,85 ),f"Messages: {messages:,}",font =font_small ,fill =(150 ,150 ,150 ))
        draw .text ((stats_x ,115 ),f"Total XP: {xp:,}",font =font_small ,fill =(150 ,150 ,150 ))

        percentage =(progress /needed *100 )if needed >0 else 100
        draw .text ((stats_x ,145 ),f"Progress: {percentage:.1f}%",font =font_small ,fill =(150 ,150 ,150 ))

    def add_avatar_and_content_elegant (self ,draw ,member ,avatar ,xp ,progress ,needed ,messages ,level ,rank ,width ,height ,font_large ,font_medium ,font_small ):
        avatar_size =110
        avatar_x ,avatar_y =35 ,95

        for i in range (3 ):
            alpha =150 -(i *50 )
            draw .ellipse ((avatar_x -4 -i ,avatar_y -4 -i ,avatar_x +avatar_size +4 +i ,avatar_y +avatar_size +4 +i ),outline =(255 ,215 ,0 ,alpha ),width =1 )

        try :
            avatar_img =load_avatar (avatar ,avatar_size )
            draw ._image .paste (avatar_img ,(avatar_x ,avatar_y ),avatar_img )
        except Exception as e :
            draw .ellipse ((avatar_x ,avatar_y ,avatar_x +avatar_size ,avatar_y +avatar_size ),fill =(45 ,45 ,45 ))
            draw .text ((avatar_x +avatar_size //2 -15 ,avatar_y +avatar_size //2 -15 ),member .display_name [:1 ].upper (),font =font_medium ,fill =(255 ,215 ,0 ))

        info_x =175
        username =member .display_name [:16 ]

        draw .text ((info_x ,45 ),username ,font =font_large ,fill =(230 ,230 ,230 ))
        draw .text ((info_x ,80 ),f"Level {level}",font =font_medium ,fill =(200 ,170 ,0 ))
        draw .text ((info_x ,110 ),f"Rank #{rank}",font =font_medium ,fill =(180 ,180 ,180 ))

        bar_x ,bar_y =info_x ,155
        bar_width ,bar_height =490 ,22

        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =11 ,fill =(40 ,40 ,40 ))
        draw .rounded_rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),radius =11 ,outline =(100 ,80 ,0 ),width =1 )

        if needed >0 :
            progress_width =int ((progress /needed )*bar_width )
            if progress_width >0 :

                for i in range (progress_width ):
                    factor =i /progress_width if progress_width >0 else 0
                    r =255
                    g =int (150 +(65 *factor ))
                    b =0
                    draw .line ([(bar_x +i ,bar_y +2 ),(bar_x +i ,bar_y +bar_height -2 )],fill =(r ,g ,b ))

        xp_text =f"{progress:,} / {needed:,} XP"
        text_bbox =draw .textbbox ((0 ,0 ),xp_text ,font =font_small )
        text_width =text_bbox [2 ]-text_bbox [0 ]
        text_x =bar_x +(bar_width -text_width )//2
        draw .text ((text_x ,bar_y +3 ),xp_text ,font =font_small ,fill =(220 ,220 ,220 ))

        stats_x =720
        draw .text ((stats_x ,85 ),f"Messages: {messages:,}",font =font_small ,fill =(180 ,180 ,180 ))
        draw .text ((stats_x ,115 ),f"Total XP: {xp:,}",font =font_small ,fill =(255 ,215 ,0 ))

        percentage =(progress /needed *100 )if needed >0 else 100
        draw .text ((stats_x ,145 ),f"Progress: {percentage:.1f}%",font =font_small ,fill =(200 ,200 ,200 ))

    def add_avatar_and_content_cyberpunk (self ,draw ,member ,avatar ,xp ,progress ,needed ,messages ,level ,rank ,width ,height ,font_large ,font_medium ,font_small ):
        avatar_size =100
        avatar_x ,avatar_y =40 ,100

        try :
            avatar_img =load_avatar (avatar ,avatar_size ,square =True )
            draw ._image .paste (avatar_img ,(avatar_x ,avatar_y ),avatar_img )
        except Exception as e :
            draw .rectangle ((avatar_x ,avatar_y ,avatar_x +avatar_size ,avatar_y +avatar_size ),fill =(45 ,45 ,45 ))
            draw .text ((avatar_x +avatar_size //2 -15 ,avatar_y +avatar_size //2 -15 ),member .display_name [:1 ].upper (),font =font_medium ,fill =(148 ,0 ,211 ))

        text_color =(148 ,0 ,211 )
        info_x =170
        username =member .display_name [:15 ]

        draw .text ((info_x ,50 ),username ,font =font_large ,fill =text_color )
        draw .text ((info_x ,85 ),f"Level {level}",font =font_medium ,fill =text_color )
        draw .text ((info_x ,115 ),f"Rank #{rank}",font =font_medium ,fill =text_color )

        bar_x ,bar_y =info_x ,160
        bar_width ,bar_height =480 ,20

        draw .rectangle ((bar_x ,bar_y ,bar_x +bar_width ,bar_y +bar_height ),fill =(30 ,30 ,30 ))

        if needed >0 :
            progress_width =int ((progress /needed )*bar_width )
            if progress_width >0 :
                draw .rectangle ((bar_x ,bar_y ,bar_x +progress_width ,bar_y +bar_height ),fill =text_color )

        xp_text =f"{progress:,} / {needed:,} XP"
        text_bbox =draw .textbbox ((0 ,0 ),xp_text ,font =font_small )
        text_width =text_bbox [2 ]-text_bbox [0 ]
        text_x =bar_x +(bar_width -text_width )//2
        draw .text ((text_x ,bar_y +2 ),xp_text ,font =font_small ,fill =(220 ,220 ,220 ))

        stats_x =700
        draw .text ((stats_x ,85 ),f"Messages: {messages:,}",font =font_small ,fill =text_color )
        draw .text ((stats_x ,115 ),f"Total XP: {xp:,}",font =font_small ,fill =text_color )

        percentage =(progress /needed *100 )if needed >0 else 100
        draw .text ((stats_x ,145 ),f"Progress: {percentage:.1f}%",font =font_small ,fill =text_color )

    @level .command (name ="rank",description ="View your current rank and level")
    async def rank (self ,ctx ,member :Optional [discord .Member ]=None ):
        member =member or ctx .author
        guild_id =ctx .guild .id
        await ctx .defer ()

        try :
            rank_card =await self .create_rank_card (member ,guild_id )

            if rank_card :
                if isinstance (rank_card ,str ):

                    await ctx .send (rank_card )
                else :

                    file =discord .File (fp =rank_card ,filename ="rank_card.png")
                    await ctx .send (file =file )
                try :
                    rank_card .close ()
                except :
                    pass
            else :
                await self .command_failed (ctx )
        except Exception as e :
            logger .error (f"Error in rank command: {e}")
            await self .command_failed (ctx )

    @level .command (name ="settings",description ="Configure leveling settings",aliases =['config'])
    @commands .has_permissions (administrator =True )
    async def settings (self ,ctx ):
        try :
            current_settings =await self .get_guild_settings (ctx .guild .id )

            if hasattr (ctx ,'interaction')and ctx .interaction :
                modal =LevelConfigModal (self ,current_settings )
                await ctx .interaction .response .send_modal (modal )
            else :

                await self .interactive_setup (ctx ,current_settings )

        except Exception as e :
            logger .error (f"Error in settings command: {e}")
            await self .command_failed (ctx )

    async def interactive_setup (self ,ctx ,current_settings ):
        try :
            embed =discord .Embed (
            title ="🔧 Interactive Leveling Setup",
            description ="Let's configure your leveling system! I'll ask you a few questions.\n"
            "Type `cancel` at any time to stop, or `skip` to keep current value.\n\n"
            "**Current Settings:**",
            color =0x000000 ,
            timestamp =datetime .now (timezone .utc )
            )

            embed .add_field (
            name ="Current Configuration",
            value =f"🔧 Status: {E.ENABLED + ' Enabled' if current_settings.get('enabled', False) else E.DISABLED + ' Disabled'}\n"
            f"💎 XP per Message: {current_settings.get('xp_per_message', 20)}\n"
            f"🎨 Embed Color: {current_settings.get('embed_color', '#000000')}\n"
            f"🖼️ Thumbnail: {E.ENABLED + ' Yes' if current_settings.get('thumbnail_enabled', True) else E.DISABLED + ' No'}\n"
            f"📢 Level Channel: {'Set' if current_settings.get('channel_id') else 'Not set'}",
            inline =False
            )

            setup_msg =await ctx.send(view=V2.embed_to_v2(embed))

            def check (m ):
                return m .author ==ctx .author and m .channel ==ctx .channel

            await ctx .send (view=V2.simple("💎 **How much XP should users get per message?** (1-999)\n"
            f"Current: `{current_settings.get('xp_per_message', 20)}`"))

            try :
                xp_msg =await self .bot .wait_for ('message',check =check ,timeout =60 )
                if xp_msg .content .lower ()=='cancel':
                    await ctx .send (view=V2.simple(f"{E.ERROR} Setup cancelled."))
                    return

                if xp_msg .content .lower ()=='skip':
                    xp_per_message =current_settings .get ('xp_per_message',20 )
                else :
                    xp_per_message =int (xp_msg .content )
                    if xp_per_message <1 or xp_per_message >999 :
                        await ctx .send (view=V2.simple(f"{E.ERROR} XP must be between 1 and 999. Using current value."))
                        xp_per_message =current_settings .get ('xp_per_message',20 )
            except (ValueError ,asyncio .TimeoutError ):
                await ctx .send (view=V2.simple("⏰ Timeout or invalid input. Using current value."))
                xp_per_message =current_settings .get ('xp_per_message',20 )

            current_msg =current_settings .get ('level_message','Congratulations {user}! You have reached level {level}!')
            await ctx .send (view=V2.simple("💬 **What should the level-up message say?**\n"
            f"Available placeholders: `{'{user}'}`, `{'{username}'}`, `{'{level}'}`, `{'{server}'}`\n"
            f"Current: `{current_msg[:100]}{'...' if len(current_msg) > 100 else ''}`"))

            try :
                msg_response =await self .bot .wait_for ('message',check =check ,timeout =120 )
                if msg_response .content .lower ()=='cancel':
                    await ctx .send (view=V2.simple(f"{E.ERROR} Setup cancelled."))
                    return

                if msg_response .content .lower ()=='skip':
                    level_message =current_msg
                else :
                    level_message =msg_response .content
                    if len (level_message )>2000 :
                        await ctx .send (view=V2.simple(f"{E.ERROR} Message too long (max 2000 chars). Using current value."))
                        level_message =current_msg
            except asyncio .TimeoutError :
                await ctx .send (view=V2.simple("⏰ Timeout. Using current value."))
                level_message =current_msg

            current_color =current_settings .get ('embed_color','#000000')
            await ctx .send (view=V2.simple("🎨 **What color should the level-up embeds be?** (hex format like #FF0000)\n"
            f"Current: `{current_color}`"))

            try :
                color_msg =await self .bot .wait_for ('message',check =check ,timeout =60 )
                if color_msg .content .lower ()=='cancel':
                    await ctx .send (view=V2.simple(f"{E.ERROR} Setup cancelled."))
                    return

                if color_msg .content .lower ()=='skip':
                    embed_color =current_color
                else :
                    color_input =color_msg .content .strip ()
                    if not color_input .startswith ('#'):
                        color_input ='#'+color_input

                    if validate_hex_color (color_input ):
                        embed_color =color_input
                    else :
                        await ctx .send (view=V2.simple(f"{E.ERROR} Invalid hex color. Using current value."))
                        embed_color =current_color
            except asyncio .TimeoutError :
                await ctx .send (view=V2.simple("⏰ Timeout. Using current value."))
                embed_color =current_color

            current_image =current_settings .get ('level_image','')
            await ctx .send (view=V2.simple("🖼️ **Level-up image URL** (optional, direct image link)\n"
            f"Current: `{'Set' if current_image else 'None'}`"))

            try :
                image_msg =await self .bot .wait_for ('message',check =check ,timeout =60 )
                if image_msg .content .lower ()=='cancel':
                    await ctx .send (view=V2.simple(f"{E.ERROR} Setup cancelled."))
                    return

                if image_msg .content .lower ()=='skip':
                    level_image =current_image
                else :
                    level_image =image_msg .content .strip ()if image_msg .content .strip ().lower ()!='none'else None
                    if level_image and len (level_image )>500 :
                        await ctx .send (view=V2.simple(f"{E.ERROR} URL too long. Using current value."))
                        level_image =current_image
                    elif level_image and not is_image_url (level_image ):
                        await ctx .send (view=V2.simple(f"{E.ERROR} Invalid image URL. Using current value."))
                        level_image =current_image
            except asyncio .TimeoutError :
                await ctx .send (view=V2.simple("⏰ Timeout. Using current value."))
                level_image =current_image

            current_thumb =current_settings .get ('thumbnail_enabled',True )
            await ctx .send (view=V2.simple("🖼️ **Show user avatar thumbnail in level-up messages?** (yes/no)\n"
            f"Current: `{'Yes' if current_thumb else 'No'}`"))

            try :
                thumb_msg =await self .bot .wait_for ('message',check =check ,timeout =60 )
                if thumb_msg .content .lower ()=='cancel':
                    await ctx .send (view=V2.simple(f"{E.ERROR} Setup cancelled."))
                    return

                if thumb_msg .content .lower ()=='skip':
                    thumbnail_enabled =current_thumb
                else :
                    thumbnail_enabled =thumb_msg .content .lower ()in ['yes','y','true','1','on','enable']
            except asyncio .TimeoutError :
                await ctx .send (view=V2.simple("⏰ Timeout. Using current value."))
                thumbnail_enabled =current_thumb

            embed_color_int =hex_to_int (embed_color )
            level_image_final =level_image if level_image and level_image .strip ()else None

            async with aiosqlite .connect ("db/leveling.db")as db :

                async with db .execute ("SELECT guild_id FROM leveling_settings WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    exists =await cursor .fetchone ()

                if exists :

                    await db .execute ("""
                        UPDATE leveling_settings
                        SET enabled = 1, xp_per_message = ?, level_message = ?, embed_color = ?,
                            level_image = ?, thumbnail_enabled = ?
                        WHERE guild_id = ?
                    """,(
                    xp_per_message ,
                    level_message ,
                    embed_color_int ,
                    level_image_final ,
                    1 if thumbnail_enabled else 0 ,
                    ctx .guild .id
                    ))
                else :

                    await db .execute ("""
                        INSERT INTO leveling_settings
                        (guild_id, enabled, xp_per_message, level_message, embed_color, level_image, thumbnail_enabled,
                         min_xp, max_xp, cooldown_seconds, dm_level_up, channel_id)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,(
                    ctx .guild .id ,
                    1 ,
                    xp_per_message ,
                    level_message ,
                    embed_color_int ,
                    level_image_final ,
                    1 if thumbnail_enabled else 0 ,
                    15 ,
                    25 ,
                    60 ,
                    0 ,
                    None
                    ))

                await db .commit ()
            self .clear_cache (ctx .guild .id )

            final_embed =discord .Embed (
            title =f"{E.VERIFIED} Leveling System Configured!",
            description ="Your leveling system has been successfully set up with these settings:",
            color =embed_color_int ,
            timestamp =datetime .now (timezone .utc )
            )

            final_embed .add_field (
            name ="📊 Configuration Summary",
            value =f"🔧 **Status:** Enabled\n"
            f"💎 **XP per Message:** {xp_per_message}\n"
            f"💬 **Level-up Message:** {level_message[:50]}{'...' if len(level_message) > 50 else ''}\n"
            f"🎨 **Embed Color:** {embed_color}\n"
            f"🖼️ **Level-up Image:** {'Set' if level_image_final else 'None'}\n"
            f"🖼️ **Show Thumbnail:** {'Yes' if thumbnail_enabled else 'No'}",
            inline =False
            )

            final_embed .add_field (
            name ="🚀 Next Steps",
            value ="• Use `!level channel #channel` to set announcement channel\n"
            "• Use `!level rewards add <level> @role` to add level rewards\n"
            "• Use `!level rank` to view your rank card\n"
            "• Users will now gain XP from messages!",
            inline =False
            )

            view =PlaceholdersView ()
            await ctx.send(view=V2.from_view(final_embed, view))

        except Exception as e :
            logger .error (f"Error in interactive setup: {e}")
            await self .command_failed (ctx )

    @level .command (name ="setxp",description ="Set XP amount per message")
    @commands .has_permissions (administrator =True )
    async def setxp (self ,ctx ,amount :int ):
        try :
            if amount <1 or amount >999 :
                await ctx .send (view=V2.simple(f"{E.ERROR} XP per message must be between 1 and 999!"))
                return

            async with aiosqlite .connect (self .db_path )as db :
                async with db .execute ("SELECT guild_id FROM leveling_settings WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    exists =await cursor .fetchone ()

                if exists :
                    await db .execute ("UPDATE leveling_settings SET xp_per_message = ? WHERE guild_id = ?",(amount ,ctx .guild .id ))
                else :
                    await db .execute ("INSERT INTO leveling_settings (guild_id, xp_per_message) VALUES (?, ?)",(ctx .guild .id ,amount ))

                await db .commit ()
            self .clear_cache (ctx .guild .id )

            embed =discord .Embed (
            title =f"{E.VERIFIED} XP Amount Updated",
            description =f"XP per message has been set to **{amount} XP**",
            color =0x00FF00 ,
            timestamp =datetime .now (timezone .utc )
            )
            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error (f"Error setting XP amount: {e}")
            await self .command_failed (ctx )

    @level .command (name ="setmessage",description ="Set level-up message")
    @commands .has_permissions (administrator =True )
    async def setmessage (self ,ctx ,*,message :str ):
        try :
            if len (message )>2000 :
                await ctx .send (view=V2.simple(f"{E.ERROR} Level-up message must be less than 2000 characters!"))
                return

            async with aiosqlite .connect (self .db_path )as db :
                async with db .execute ("SELECT guild_id FROM leveling_settings WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    exists =await cursor .fetchone ()

                if exists :
                    await db .execute ("UPDATE leveling_settings SET level_message = ? WHERE guild_id = ?",(message ,ctx .guild .id ))
                else :
                    await db .execute ("INSERT INTO leveling_settings (guild_id, level_message) VALUES (?, ?)",(ctx .guild .id ,message ))

                await db .commit ()
            self .clear_cache (ctx .guild .id )

            embed =discord .Embed (
            title =f"{E.VERIFIED} Level-Up Message Updated",
            description =f"Level-up message has been set to:\n```{message}```",
            color =0x00FF00 ,
            timestamp =datetime .now (timezone .utc )
            )
            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error (f"Error setting level message: {e}")
            await self .command_failed (ctx )

    @level .command (name ="setcolor",description ="Set embed color")
    @commands .has_permissions (administrator =True )
    async def setcolor (self ,ctx ,color :str ):
        try :

            if not color .startswith ('#'):
                color ='#'+color

            if not validate_hex_color (color ):
                await ctx .send (view=V2.simple(f"{E.ERROR} Invalid hex color format! Use format like #FF0000"))
                return

            color_int =hex_to_int (color )

            async with aiosqlite .connect (self .db_path )as db :
                async with db .execute ("SELECT guild_id FROM leveling_settings WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    exists =await cursor .fetchone ()

                if exists :
                    await db .execute ("UPDATE leveling_settings SET embed_color = ? WHERE guild_id = ?",(color_int ,ctx .guild .id ))
                else :
                    await db .execute ("INSERT INTO leveling_settings (guild_id, embed_color) VALUES (?, ?)",(ctx .guild .id ,color_int ))

                await db .commit ()
            self .clear_cache (ctx .guild .id )

            embed =discord .Embed (
            title =f"{E.VERIFIED} Embed Color Updated",
            description =f"Embed color has been set to **{color}**",
            color =color_int ,
            timestamp =datetime .now (timezone .utc )
            )
            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error (f"Error setting embed color: {e}")
            await self .command_failed (ctx )

    @level .command (name ="thumbnail",description ="Toggle user thumbnail in level-up messages")
    @commands .has_permissions (administrator =True )
    async def thumbnail (self ,ctx ,setting :str ):
        try :
            setting =setting .lower ()
            if setting not in ['on','off','true','false','yes','no','enable','disable']:
                await ctx .send (view=V2.simple(f"{E.ERROR} Use: `on/off`, `true/false`, `yes/no`, or `enable/disable`"))
                return

            enabled =setting in ['on','true','yes','enable']

            async with aiosqlite .connect (self .db_path )as db :
                async with db .execute ("SELECT guild_id FROM leveling_settings WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    exists =await cursor .fetchone ()

                if exists :
                    await db .execute ("UPDATE leveling_settings SET thumbnail_enabled = ? WHERE guild_id = ?",(1 if enabled else 0 ,ctx .guild .id ))
                else :
                    await db .execute ("INSERT INTO leveling_settings (guild_id, thumbnail_enabled) VALUES (?, ?)",(ctx .guild .id ,1 if enabled else 0 ))

                await db .commit ()
            self .clear_cache (ctx .guild .id )

            embed =discord .Embed (
            title =f"{E.VERIFIED} Thumbnail Setting Updated",
            description =f"User thumbnails in level-up messages: {E.ENABLED + ' **Enabled**' if enabled else E.DISABLED + ' **Disabled**'}",
            color =0x00FF00 ,
            timestamp =datetime .now (timezone .utc )
            )
            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error (f"Error setting thumbnail: {e}")
            await self .command_failed (ctx )

    @level .command (name ="cooldown",description ="Set message cooldown in seconds")
    @commands .has_permissions (administrator =True )
    async def cooldown (self ,ctx ,seconds :int ):
        try :
            if seconds <0 or seconds >3600 :
                await ctx .send (view=V2.simple(f"{E.ERROR} Cooldown must be between 0 and 3600 seconds (1 hour)!"))
                return

            async with aiosqlite .connect (self .db_path )as db :
                async with db .execute ("SELECT guild_id FROM leveling_settings WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    exists =await cursor .fetchone ()

                if exists :
                    await db .execute ("UPDATE leveling_settings SET cooldown_seconds = ? WHERE guild_id = ?",(seconds ,ctx .guild .id ))
                else :
                    await db .execute ("INSERT INTO leveling_settings (guild_id, cooldown_seconds) VALUES (?, ?)",(ctx .guild .id ,seconds ))

                await db .commit ()
            self .clear_cache (ctx .guild .id )

            embed =discord .Embed (
            title =f"{E.VERIFIED} Cooldown Updated",
            description =f"Message cooldown has been set to **{seconds} seconds**",
            color =0x00FF00 ,
            timestamp =datetime .now (timezone .utc )
            )
            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error (f"Error setting cooldown: {e}")
            await self .command_failed (ctx )

    @level .group (name ="rewards",invoke_without_command =True ,description ="Manage level rewards")
    async def rewards (self ,ctx ):
        if ctx .invoked_subcommand is None :
            await ctx .send_help (ctx .command )

    @rewards .command (name ="add",description ="Add a level reward")
    @commands .has_permissions (administrator =True )
    async def rewards_add (self ,ctx ,level :int ,role :discord .Role ,remove_previous :bool =False ):
        try :
            if level <=0 :
                await ctx .send (view=V2.simple("Level must be greater than 0."))
                return

            async with aiosqlite .connect ("db/leveling.db")as db :
                await db .execute (
                "INSERT OR REPLACE INTO level_rewards (guild_id, level, role_id, remove_previous) VALUES (?, ?, ?, ?)",
                (ctx .guild .id ,level ,role .id ,int (remove_previous ))
                )
                await db .commit ()

            await ctx .send (view=V2.simple(f"Added reward {role.mention} for level {level} (Remove Previous: {remove_previous})"))
        except Exception as e :
            logger .error (f"Error in rewards add command: {e}")
            await self .command_failed (ctx )

    @rewards .command (name ="remove",description ="Remove a level reward")
    @commands .has_permissions (administrator =True )
    async def rewards_remove (self ,ctx ,level :int ):
        try :
            async with aiosqlite .connect ("db/leveling.db")as db :
                await db .execute (
                "DELETE FROM level_rewards WHERE guild_id = ? AND level = ?",
                (ctx .guild .id ,level )
                )
                await db .commit ()

            await ctx .send (view=V2.simple(f"Removed reward for level {level}"))
        except Exception as e :
            logger .error (f"Error in rewards remove command: {e}")
            await self .command_failed (ctx )

    @rewards .command (name ="list",description ="List all level rewards")
    @commands .has_permissions (administrator =True )
    async def rewards_list (self ,ctx ):
        try :
            async with aiosqlite .connect ("db/leveling.db")as db :
                async with db .execute (
                "SELECT level, role_id, remove_previous FROM level_rewards WHERE guild_id = ? ORDER BY level",
                (ctx .guild .id ,)
                )as cursor :
                    rewards =await cursor .fetchall ()

            if not rewards :
                await ctx .send (view=V2.simple("No level rewards configured."))
                return

            embed =discord .Embed (title ="Level Rewards",color =0x000000 ,timestamp =datetime .now (timezone .utc ))
            for level ,role_id ,remove_previous in rewards :
                role =ctx .guild .get_role (role_id )
                role_name =role .mention if role else "Role not found"
                embed .add_field (name =f"Level {level}",value =f"Role: {role_name} (Remove Previous: {remove_previous})",inline =False )

            await ctx.send(view=V2.embed_to_v2(embed))
        except Exception as e :
            logger .error (f"Error in rewards list command: {e}")
            await self .command_failed (ctx )

    @level .group (name ="multiplier",invoke_without_command =True ,description ="Manage XP multipliers")
    async def multiplier (self ,ctx ):
        if ctx .invoked_subcommand is None :
            await ctx .send_help (ctx .command )

    @multiplier .command (name ="add",description ="Add an XP multiplier")
    @commands .has_permissions (administrator =True )
    async def multiplier_add (self ,ctx ,target_type :str ,target :str ,multiplier :float ):
        try :
            if target_type not in ["role","channel"]:
                await ctx .send (view=V2.simple("Invalid target type. Must be 'role' or 'channel'."))
                return

            if not 0 <multiplier <=1000 :
                await ctx .send (view=V2.simple("Multiplier must be greater than 0 and at most 1000."))
                return

            target_id =parse_target_id (target )
            found =target_id and (ctx .guild .get_role (target_id )if target_type =="role"else ctx .guild .get_channel (target_id ))
            if not found :
                await ctx .send (view=V2.simple(f"Invalid {target_type} ID."))
                return

            async with aiosqlite .connect ("db/leveling.db")as db :
                await db .execute (
                "INSERT OR REPLACE INTO xp_multipliers (guild_id, target_id, target_type, multiplier) VALUES (?, ?, ?, ?)",
                (ctx .guild .id ,target_id ,target_type ,multiplier )
                )
                await db .commit ()
            self .clear_cache (ctx .guild .id )

            await ctx .send (view=V2.simple(f"Added {multiplier}x multiplier for {target_type} {target}"))
        except Exception as e :
            logger .error (f"Error in multiplier add command: {e}")
            await self .command_failed (ctx )

    @multiplier .command (name ="remove",description ="Remove an XP multiplier")
    @commands .has_permissions (administrator =True )
    async def multiplier_remove (self ,ctx ,target_type :str ,target :str ):
        try :
            if target_type not in ["role","channel"]:
                await ctx .send (view=V2.simple("Invalid target type. Must be 'role' or 'channel'."))
                return

            # No lookup: entries for deleted roles and channels must be removable too.
            target_id =parse_target_id (target )
            if not target_id :
                await ctx .send (view=V2.simple(f"Invalid {target_type} ID."))
                return

            async with aiosqlite .connect ("db/leveling.db")as db :
                await db .execute (
                "DELETE FROM xp_multipliers WHERE guild_id = ? AND target_id = ? AND target_type = ?",
                (ctx .guild .id ,target_id ,target_type )
                )
                await db .commit ()
            self .clear_cache (ctx .guild .id )

            await ctx .send (view=V2.simple(f"Removed multiplier for {target_type} {target}"))
        except Exception as e :
            logger .error (f"Error in multiplier remove command: {e}")
            await self .command_failed (ctx )

    @multiplier .command (name ="list",description ="List all XP multipliers")
    @commands .has_permissions (administrator =True )
    async def multiplier_list (self ,ctx ):
        try :
            async with aiosqlite .connect ("db/leveling.db")as db :
                async with db .execute (
                "SELECT target_id, target_type, multiplier FROM xp_multipliers WHERE guild_id = ?",
                (ctx .guild .id ,)
                )as cursor :
                    multipliers =await cursor .fetchall ()

            if not multipliers :
                await ctx .send (view=V2.simple("No XP multipliers configured."))
                return

            embed =discord .Embed (title ="XP Multipliers",color =0x000000 ,timestamp =datetime .now (timezone .utc ))
            for target_id ,target_type ,multiplier in multipliers :
                if target_type =="role":
                    role =ctx .guild .get_role (target_id )
                    target_name =role .mention if role else f"Role not found ({target_id})"
                else :
                    channel =ctx .guild .get_channel (target_id )
                    target_name =channel .mention if channel else f"Channel not found ({target_id})"
                embed .add_field (name =f"{target_type.capitalize()}: {target_name}",value =f"Multiplier: {multiplier}x",inline =False )

            await ctx.send(view=V2.embed_to_v2(embed))
        except Exception as e :
            logger .error (f"Error in multiplier list command: {e}")
            await self .command_failed (ctx )

    @level .group (name ="blacklist",invoke_without_command =True ,description ="Manage leveling blacklists")
    async def blacklist (self ,ctx ):
        if ctx .invoked_subcommand is None :
            await ctx .send_help (ctx .command )

    @blacklist .command (name ="add",description ="Add to the leveling blacklist")
    @commands .has_permissions (administrator =True )
    async def blacklist_add (self ,ctx ,target_type :str ,target :str ):
        try :
            if target_type not in ["role","channel"]:
                await ctx .send (view=V2.simple("Invalid target type. Must be 'role' or 'channel'."))
                return

            target_id =parse_target_id (target )
            found =target_id and (ctx .guild .get_role (target_id )if target_type =="role"else ctx .guild .get_channel (target_id ))
            if not found :
                await ctx .send (view=V2.simple(f"Invalid {target_type} ID."))
                return

            async with aiosqlite .connect ("db/leveling.db")as db :
                await db .execute (
                "INSERT OR REPLACE INTO leveling_blacklist (guild_id, target_id, target_type) VALUES (?, ?, ?)",
                (ctx .guild .id ,target_id ,target_type )
                )
                await db .commit ()
            self .clear_cache (ctx .guild .id )

            await ctx .send (view=V2.simple(f"Added {target_type} {target} to the leveling blacklist."))
        except Exception as e :
            logger .error (f"Error in blacklist add command: {e}")
            await self .command_failed (ctx )

    @blacklist .command (name ="remove",description ="Remove from the leveling blacklist")
    @commands .has_permissions (administrator =True )
    async def blacklist_remove (self ,ctx ,target_type :str ,target :str ):
        try :
            if target_type not in ["role","channel"]:
                await ctx .send (view=V2.simple("Invalid target type. Must be 'role' or 'channel'."))
                return

            # No lookup: entries for deleted roles and channels must be removable too.
            target_id =parse_target_id (target )
            if not target_id :
                await ctx .send (view=V2.simple(f"Invalid {target_type} ID."))
                return

            async with aiosqlite .connect ("db/leveling.db")as db :
                await db .execute (
                "DELETE FROM leveling_blacklist WHERE guild_id = ? AND target_id = ? AND target_type = ?",
                (ctx .guild .id ,target_id ,target_type )
                )
                await db .commit ()
            self .clear_cache (ctx .guild .id )

            await ctx .send (view=V2.simple(f"Removed {target_type} {target} from the leveling blacklist."))
        except Exception as e :
            logger .error (f"Error in blacklist remove command: {e}")
            await self .command_failed (ctx )

    @blacklist .command (name ="list",description ="List the leveling blacklist")
    @commands .has_permissions (administrator =True )
    async def blacklist_list (self ,ctx ):
        try :
            async with aiosqlite .connect ("db/leveling.db")as db :
                async with db .execute (
                "SELECT target_id, target_type FROM leveling_blacklist WHERE guild_id = ?",
                (ctx .guild .id ,)
                )as cursor :
                    blacklisted =await cursor .fetchall ()

            if not blacklisted :
                await ctx .send (view=V2.simple("The leveling blacklist is empty."))
                return

            embed =discord .Embed (title ="Leveling Blacklist",color =0x000000 ,timestamp =datetime .now (timezone .utc ))
            for target_id ,target_type in blacklisted :
                if target_type =="role":
                    role =ctx .guild .get_role (target_id )
                    target_name =role .mention if role else f"Role not found ({target_id})"
                else :
                    channel =ctx .guild .get_channel (target_id )
                    target_name =channel .mention if channel else f"Channel not found ({target_id})"
                embed .add_field (name =f"{target_type.capitalize()}: {target_name}",value ="\u200b",inline =False )

            await ctx.send(view=V2.embed_to_v2(embed))
        except Exception as e :
            logger .error (f"Error in blacklist list command: {e}")
            await self .command_failed (ctx )

    @commands .hybrid_command (name ="setlevelrole",description ="Set a role for a specific level (admin only)")
    @commands .has_permissions (administrator =True )
    async def set_level_role (self ,ctx ,level :int ,role :discord .Role ):
        try :
            if level <=0 :
                await ctx .send (view=V2.simple("Level must be greater than 0."))
                return

            async with aiosqlite .connect (self .db_path )as db :
                await db .execute ("INSERT INTO level_rewards (guild_id, level, role_id) VALUES (?, ?, ?) ON CONFLICT (guild_id, level) DO UPDATE SET role_id = excluded.role_id",(ctx .guild .id ,level ,role .id ))
                await db .commit ()

            await ctx .send (view=V2.simple(f"Set role {role.mention} for level {level}."))
        except Exception as e :
            logger .error (f"Error setting level role: {e}")
            await self .command_failed (ctx )

    @commands .hybrid_command (name ="removelevelrole",description ="Remove a level role (admin only)")
    @commands .has_permissions (administrator =True )
    async def remove_level_role (self ,ctx ,level :int ):
        try :
            async with aiosqlite .connect (self .db_path )as db :
                await db .execute ("DELETE FROM level_rewards WHERE guild_id = ? AND level = ?",(ctx .guild .id ,level ))
                await db .commit ()

            await ctx .send (view=V2.simple(f"Removed role for level {level}."))
        except Exception as e :
            logger .error (f"Error removing level role: {e}")
            await self .command_failed (ctx )

    @commands .hybrid_command (name ="listlevelroles",description ="List all level roles (admin only)")
    @commands .has_permissions (administrator =True )
    async def list_level_roles (self ,ctx ):
        try :
            async with aiosqlite .connect (self .db_path )as db :
                async with db .execute ("SELECT level, role_id FROM level_rewards WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    roles =await cursor .fetchall ()

            if not roles :
                await ctx .send (view=V2.simple("No level roles set for this server."))
                return

            embed =discord .Embed (title ="Level Roles",color =0x000000 ,timestamp =datetime .now (timezone .utc ))
            for level ,role_id in roles :
                role =ctx .guild .get_role (role_id )
                role_name =role .mention if role else "Role not found"
                embed .add_field (name =f"Level {level}",value =f"Role: {role_name}",inline =False )

            await ctx.send(view=V2.embed_to_v2(embed))
        except Exception as e :
            logger .error (f"Error listing level roles: {e}")
            await self .command_failed (ctx )

    async def save_xp (self ,guild_id :int ,user_id :int ,xp :int ):
        async with aiosqlite .connect (self .db_path )as db :
            await db .execute (
            "INSERT INTO user_xp (guild_id, user_id, xp) VALUES (?, ?, ?) ON CONFLICT (guild_id, user_id) DO UPDATE SET xp = excluded.xp",
            (guild_id ,user_id ,xp )
            )
            await db .commit ()

    @commands .hybrid_command (name ="resetxp",description ="Reset a user's XP (admin only)")
    @commands .has_permissions (administrator =True )
    async def reset_xp (self ,ctx ,member :discord .Member ):
        try :
            await self .save_xp (ctx .guild .id ,member .id ,0 )

            await ctx .send (view=V2.simple(f"Successfully reset XP for {member.mention}."))
        except Exception as e :
            logger .error (f"Error resetting XP: {e}")
            await self .command_failed (ctx )

    @commands .hybrid_command (name ="setxp",description ="Set a user's XP (admin only)")
    @commands .has_permissions (administrator =True )
    async def set_xp (self ,ctx ,member :discord .Member ,xp :int ):
        try :
            if not 0 <=xp <=10 **12 :
                await ctx .send (view=V2.simple(f"{E.ERROR} XP must be between 0 and 1,000,000,000,000."))
                return

            await self .save_xp (ctx .guild .id ,member .id ,xp )

            await ctx .send (view=V2.simple(f"Successfully set XP for {member.mention} to {xp:,}."))
        except Exception as e :
            logger .error (f"Error setting XP: {e}")
            await self .command_failed (ctx )

    @commands .hybrid_command (name ="setlevel",description ="Set a user's level (admin only)")
    @commands .has_permissions (administrator =True )
    async def set_level (self ,ctx ,member :discord .Member ,level :int ):
        try :
            if not 0 <=level <=100000 :
                await ctx .send (view=V2.simple(f"{E.ERROR} Level must be between 0 and 100,000."))
                return

            await self .save_xp (ctx .guild .id ,member .id ,calculate_xp_for_level (level ))

            await ctx .send (view=V2.simple(f"Successfully set level for {member.mention} to {level:,}."))
        except Exception as e :
            logger .error (f"Error setting level: {e}")
            await self .command_failed (ctx )

    @level .command (name ="placeholders",description ="Show available placeholders for level-up messages")
    async def placeholders (self ,ctx ):
        embed =discord .Embed (
        title ="📝 Available Placeholders",
        description =(
        "**You can use these placeholders in your level-up message:**\n\n"
        "`{user}` - Mentions the user (@username)\n"
        "`{username}` - User's display name\n"
        "`{level}` - The new level reached\n"
        "`{server}` - Server name\n\n"
        "**Example:**\n"
        "`Congratulations {user}! You've reached level {level} in {server}!`"
        ),
        color =0x00BFFF ,
        timestamp =datetime .now (timezone .utc )
        )
        await ctx.send(view=V2.embed_to_v2(embed))

    @level .command (name ="enable",description ="Enable the leveling system")
    @commands .has_permissions (administrator =True )
    async def enable (self ,ctx ):
        try :
            async with aiosqlite .connect (self .db_path )as db :

                async with db .execute ("SELECT enabled FROM leveling_settings WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    result =await cursor .fetchone ()

                if result :
                    if result [0 ]==1 :
                        await ctx .send (view=V2.simple(f"{E.WARN} Leveling system is already enabled!"))
                        return

                    await db .execute ("UPDATE leveling_settings SET enabled = 1 WHERE guild_id = ?",(ctx .guild .id ,))
                else :

                    await db .execute ("INSERT INTO leveling_settings (guild_id, enabled) VALUES (?, 1)",(ctx .guild .id ,))

                await db .commit ()
            self .clear_cache (ctx .guild .id )

            embed =discord .Embed (
            title =f"{E.ENABLED} Leveling System Enabled",
            description ="The leveling system has been successfully enabled for this server!\n\n"
            "**Next Steps:**\n"
            "• Use `/level settings` to configure XP rates and messages\n"
            "• Use `/level channel` to set level-up announcement channel\n"
            "• Use `/level rewards add` to set up level rewards",
            color =0x00FF00 ,
            timestamp =datetime .now (timezone .utc )
            )
            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error (f"Error enabling leveling system: {e}")
            await self .command_failed (ctx )

    @level .command (name ="disable",description ="Disable the leveling system")
    @commands .has_permissions (administrator =True )
    async def disable (self ,ctx ):
        try :
            async with aiosqlite .connect (self .db_path )as db :

                async with db .execute ("SELECT enabled FROM leveling_settings WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    result =await cursor .fetchone ()

                if not result :
                    await ctx .send (view=V2.simple(f"{E.WARN} Leveling system is not configured for this server!"))
                    return

                if result [0 ]==0 :
                    await ctx .send (view=V2.simple(f"{E.WARN} Leveling system is already disabled!"))
                    return

                await db .execute ("UPDATE leveling_settings SET enabled = 0 WHERE guild_id = ?",(ctx .guild .id ,))
                await db .commit ()
            self .clear_cache (ctx .guild .id )

            embed =discord .Embed (
            title =f"{E.DISABLED} Leveling System Disabled",
            description ="The leveling system has been disabled for this server.\n\n"
            "**What this means:**\n"
            "• Users will no longer gain XP from messages\n"
            "• Level-up notifications will stop\n"
            "• Existing user data is preserved\n"
            "• Use `/level enable` to re-enable anytime",
            color =0xFF0000 ,
            timestamp =datetime .now (timezone .utc )
            )
            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error (f"Error disabling leveling system: {e}")
            await self .command_failed (ctx )

    @level .command (name ="stats",description ="View detailed level statistics")
    async def stats (self ,ctx ,member :Optional [discord .Member ]=None ):
        member =member or ctx .author
        guild_id =ctx .guild .id
        await ctx .defer ()

        try :

            xp ,level ,messages =await self .get_user_data (guild_id ,member .id )
            rank =await self .get_user_rank (guild_id ,member .id )

            current_level ,progress ,needed =get_level_progress (xp )
            next_level =level +1
            percentage =(progress /needed *100 )if needed >0 else 100

            async with aiosqlite .connect ("db/leveling.db")as db :
                async with db .execute (
                "SELECT COUNT(*) FROM user_xp WHERE guild_id = ? AND xp > 0",
                (guild_id ,)
                )as cursor :
                    total_members =(await cursor .fetchone ())[0 ]

            avg_xp_per_message =(xp /messages )if messages >0 else 0
            xp_to_next_level =needed -progress

            embed =discord .Embed (
            title =f"📊 Level Statistics for {member.display_name}",
            color =0x000000 ,
            timestamp =datetime .now (timezone .utc )
            )

            embed .add_field (
            name ="🎯 Basic Stats",
            value =f"**Level:** {level:,}\n"
            f"**Total XP:** {format_number(xp)}\n"
            f"**Server Rank:** #{rank:,} / {total_members:,}\n"
            f"**Messages Sent:** {format_number(messages)}",
            inline =True
            )

            embed .add_field (
            name =f"📈 Progress to Level {next_level}",
            value =f"**Current Progress:** {format_number(progress)} / {format_number(needed)} XP\n"
            f"**Percentage:** {percentage:.1f}%\n"
            f"**XP Needed:** {format_number(xp_to_next_level)}\n"
            f"**Progress Bar:** {get_progress_bar(progress, needed, 15)}",
            inline =True
            )

            embed .add_field (
            name ="📊 Additional Stats",
            value =f"**Avg XP/Message:** {avg_xp_per_message:.1f}\n"
            f"**XP for Level {level}:** {format_number(calculate_xp_for_level(level))}\n"
            f"**XP for Level {next_level}:** {format_number(calculate_xp_for_level(next_level))}\n"
            f"**Total Levels Gained:** {level:,}",
            inline =True
            )

            percentile =((total_members -rank +1 )/total_members *100 )if total_members >0 else 0

            if xp <=0 :
                tier ="🌱 Newcomer"
                tier_color =0x98FB98
            elif rank ==1 :
                tier ="🏆 Champion"
                tier_color =0xFFD700
            elif rank <=3 :
                tier ="🥇 Elite"
                tier_color =0xC0C0C0
            elif rank <=10 :
                tier ="⭐ Expert"
                tier_color =0xCD7F32
            elif percentile >=90 :
                tier ="💎 Advanced"
                tier_color =0x00FFFF
            elif percentile >=70 :
                tier ="🔥 Experienced"
                tier_color =0xFF4500
            elif percentile >=50 :
                tier ="⚡ Intermediate"
                tier_color =0xFFFF00
            elif percentile >=25 :
                tier ="🌟 Beginner"
                tier_color =0x90EE90
            else :
                tier ="🌱 Newcomer"
                tier_color =0x98FB98

            embed .add_field (
            name ="🏅 Rank Information",
            value =f"**Tier:** {tier}\n"
            f"**Percentile:** Top {100-percentile:.1f}%\n"
            f"**Users Below:** {max(0, total_members - rank):,}\n"
            f"**Users Above:** {rank - 1:,}",
            inline =False
            )

            embed .color =tier_color

            embed .set_thumbnail (url =member .display_avatar .url )

            embed .set_footer (
            text =f"Requested by {ctx.author.display_name} • {ctx.guild.name}",
            icon_url =ctx .author .display_avatar .url
            )

            rank_card =await self .create_rank_card (member ,guild_id )

            if rank_card and not isinstance (rank_card ,str ):

                file =discord .File (fp =rank_card ,filename ="rank_card.png")
                embed .set_image (url ="attachment://rank_card.png")
                await ctx.send(file=file, view=V2.embed_to_v2(embed))
                try :
                    rank_card .close ()
                except :
                    pass
            else :

                await ctx.send(view=V2.embed_to_v2(embed))
                if isinstance (rank_card ,str ):

                    await ctx .send (view=V2.simple(f"```{rank_card}```"))

        except Exception as e :
            logger .error (f"Error in level stats command: {e}")
            await self .command_failed (ctx )

    @level .command (name ="channel",description ="Set the level-up announcement channel")
    @commands .has_permissions (administrator =True )
    async def channel (self ,ctx ,channel :discord .TextChannel ):
        try :
            async with aiosqlite .connect (self .db_path )as db :

                async with db .execute ("SELECT guild_id FROM leveling_settings WHERE guild_id = ?",(ctx .guild .id ,))as cursor :
                    result =await cursor .fetchone ()

                if result :
                    await db .execute ("UPDATE leveling_settings SET channel_id = ? WHERE guild_id = ?",(channel .id ,ctx .guild .id ))
                else :
                    await db .execute ("INSERT INTO leveling_settings (guild_id, channel_id) VALUES (?, ?)",(ctx .guild .id ,channel .id ))

                await db .commit ()
            self .clear_cache (ctx .guild .id )

            embed =discord .Embed (
            title ="📢 Level-Up Channel Set",
            description =f"Level-up messages will now be sent in {channel.mention}\n\n"
            "**Note:** Make sure the bot has permission to send messages in this channel!",
            color =0x00BFFF ,
            timestamp =datetime .now (timezone .utc )
            )
            await ctx.send(view=V2.embed_to_v2(embed))

        except Exception as e :
            logger .error (f"Error setting level channel: {e}")
            await self .command_failed (ctx )

async def setup(bot):
    await bot.add_cog(Leveling(bot))
