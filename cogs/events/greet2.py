import discord
import aiosqlite
import json
import re
import asyncio
from discord .ext import commands
from core.v2 import V2
from utils.logger import logger

MAX_ATTEMPTS =3

class greet (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .join_queue ={}
        self .processing =set ()
        self .bot .loop .create_task (self .setup_database ())

    async def setup_database (self ):
        async with aiosqlite .connect ("db/welcome.db")as db :
            await db .execute ('''
                CREATE TABLE IF NOT EXISTS welcome (
                    guild_id INTEGER PRIMARY KEY,
                    welcome_type TEXT,
                    welcome_message TEXT,
                    channel_id INTEGER,
                    embed_data TEXT,
                    auto_delete_duration INTEGER
                )
            ''')
            await db .commit ()

    async def safe_format (self ,text ,placeholders ):
        placeholders_lower ={k .lower ():v for k ,v in placeholders .items ()}
        def replace_var (match ):
            var_name =match .group (1 ).lower ()
            value =placeholders_lower .get (var_name ,f"{{{var_name}}}")
            return str (value )
        return re .sub (r"\{(\w+)\}",replace_var ,text or "")

    @commands .Cog .listener ()
    async def on_member_join (self ,member ):
        if member .bot :
            return
        if member .guild .id not in self .join_queue :
            self .join_queue [member .guild .id ]=[]
        self .join_queue [member .guild .id ].append ((member ,1 ))
        if member .guild .id not in self .processing :
            self .processing .add (member .guild .id )
            await self .process_queue (member .guild )

    async def process_queue (self ,guild ):
        # Whatever happens to one welcome, the queue must go on and be usable again afterwards.
        try :
            while self .join_queue [guild .id ]:
                member ,attempt =self .join_queue [guild .id ].pop (0 )
                try :
                    sent =await self .send_welcome (guild ,member )
                except discord .HTTPException as e :
                    # Only temporary errors are worth another try. A 400 would fail the same way forever.
                    if (e .status ==429 or e .status >=500 )and attempt <MAX_ATTEMPTS :
                        self .join_queue [guild .id ].append ((member ,attempt +1 ))
                        await asyncio .sleep (5 *attempt )
                    else :
                        logger .error ("WELCOME",f"Could not welcome {member.id} in guild {guild.id}: {e}")
                    continue
                except Exception as e :
                    logger .error ("WELCOME",f"Could not welcome {member.id} in guild {guild.id}: {e!r}")
                    continue
                if sent :
                    await asyncio .sleep (2 )
        finally :
            self .processing .discard (guild .id )

    async def send_welcome (self ,guild ,member ):
        async with aiosqlite .connect ("db/welcome.db")as db :
            async with db .execute ("SELECT welcome_type, welcome_message, channel_id, embed_data, auto_delete_duration FROM welcome WHERE guild_id = ?",(guild .id ,))as cursor :
                row =await cursor .fetchone ()
        if row is None :
            return False
        welcome_type ,welcome_message ,channel_id ,embed_data ,auto_delete_duration =row
        welcome_channel =self .bot .get_channel (channel_id )
        if not welcome_channel :
            return False
        placeholders ={
        "mention":member .mention ,
        "avatar":member .avatar .url if member .avatar else member .default_avatar .url ,
        "user":member .name ,
        "userid":member .id ,
        "user_nick":member .display_name ,
        "joindate":(member .joined_at or discord .utils .utcnow ()).strftime ("%a, %b %d, %Y"),
        "user_createdate":member .created_at .strftime ("%a, %b %d, %Y"),
        "server":guild .name ,
        "serverid":guild .id ,
        "count":guild .member_count ,
        "server_icon":guild .icon .url if guild .icon else "https://cdn.discordapp.com/embed/avatars/0.png",
        "timestamp":discord .utils .format_dt (discord .utils .utcnow ())
        }
        if welcome_type =="simple"and welcome_message :
            content =await self .safe_format (welcome_message ,placeholders )
            sent_message =await welcome_channel .send (view=V2.simple(content or "\u200b"))
        elif welcome_type =="embed"and embed_data :
            embed_info =json .loads (embed_data )
            color_value =embed_info .get ("color",None )
            embed_color =0x2f3136
            if color_value and isinstance (color_value ,str )and color_value .startswith ("#"):
                embed_color =discord .Color (int (color_value .lstrip ("#"),16 ))
            elif isinstance (color_value ,int ):
                embed_color =discord .Color (color_value )
            content =await self .safe_format (embed_info .get ("message",""),placeholders )or None
            embed =discord .Embed (
            title =await self .safe_format (embed_info .get ("title",""),placeholders ),
            description =await self .safe_format (embed_info .get ("description",""),placeholders ),
            color =embed_color
            )
            embed .timestamp =discord .utils .utcnow ()
            if embed_info .get ("footer_text"):
                embed .set_footer (
                text =await self .safe_format (embed_info ["footer_text"],placeholders ),
                icon_url =await self .safe_format (embed_info .get ("footer_icon",""),placeholders )
                )
            if embed_info .get ("author_name"):
                embed .set_author (
                name =await self .safe_format (embed_info ["author_name"],placeholders ),
                icon_url =await self .safe_format (embed_info .get ("author_icon",""),placeholders )
                )
            if embed_info .get ("thumbnail"):
                embed .set_thumbnail (url =await self .safe_format (embed_info ["thumbnail"],placeholders ))
            if embed_info .get ("image"):
                embed .set_image (url =await self .safe_format (embed_info ["image"],placeholders ))
            sent_message =await welcome_channel.send(view=V2.with_content(V2.embed_to_v2(embed), content))
        else :
            return False
        if auto_delete_duration :
            await sent_message .delete (delay =auto_delete_duration )
        return True
