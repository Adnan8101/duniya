import discord
from discord .ext import commands
from discord .ext import menus
import aiosqlite
import os
from utils .Tools import *
from typing import Union
from utils.emojis import E, emoji_url
from utils .paginator import Paginator as aegis
from core.v2 import V2

class BlacklistWordSource (menus .ListPageSource ):
    def __init__ (self ,data ):
        super ().__init__ (data ,per_page =4 )

    async def format_page (self ,menu ,entries ):
        embed =discord .Embed (
        title ="Blacklist Word [7]",
        description ="< > Duty | [ ] Optional",
        color =0x000000
        )
        for entry in entries :
            embed .add_field (name ="\u200b",value =entry ,inline =False )

        embed .set_footer (
        text ='Users having Administrator can use Blacklisted Word',
        icon_url =emoji_url(E.BLACKLIST)
        )
        return embed

DB_PATH ="db/blword.db"

async def create_blacklist_table ():
    async with aiosqlite .connect (DB_PATH )as db :
        await db .execute ("""
            CREATE TABLE IF NOT EXISTS blacklist (
                guild_id TEXT,
                word TEXT,
                PRIMARY KEY (guild_id, word)
            )
        """)
        await db .commit ()

async def create_bypass_table ():
    async with aiosqlite .connect (DB_PATH )as db :
        await db .execute ("""
            CREATE TABLE IF NOT EXISTS bypass (
                guild_id TEXT,
                user_id INTEGER,
                PRIMARY KEY (guild_id, user_id)
            )
        """)
        await db .commit ()

async def create_bypass_roles_table ():
    async with aiosqlite .connect (DB_PATH )as db :
        await db .execute ("""
            CREATE TABLE IF NOT EXISTS bypass_roles (
                guild_id TEXT,
                role_id INTEGER,
                PRIMARY KEY (guild_id, role_id)
            )
        """)
        await db .commit ()

class Blacklist (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .filters ={}
        self .changes =0
        self .bot .loop .create_task (create_blacklist_table ())
        self .bot .loop .create_task (create_bypass_table ())
        self .bot .loop .create_task (create_bypass_roles_table ())

    async def is_word_blacklisted (self ,guild_id ,word ):
        async with aiosqlite .connect (DB_PATH )as db :
            async with db .execute ("SELECT * FROM blacklist WHERE guild_id = ? AND word = ?",(guild_id ,word ))as cursor :
                return await cursor .fetchone ()is not None

    async def add_word_to_blacklist (self ,guild_id ,word ):
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ("INSERT INTO blacklist (guild_id, word) VALUES (?, ?)",(guild_id ,word ))
            await db .commit ()
        self .forget_filter (guild_id )

    async def remove_word_from_blacklist (self ,guild_id ,word ):
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ("DELETE FROM blacklist WHERE guild_id = ? AND word = ?",(guild_id ,word ))
            await db .commit ()
        self .forget_filter (guild_id )

    async def get_blacklisted_words (self ,guild_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            async with db .execute ("SELECT word FROM blacklist WHERE guild_id = ?",(guild_id ,))as cursor :
                return [row [0 ]async for row in cursor ]

    async def is_user_bypassed (self ,guild_id ,user_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            async with db .execute ("SELECT * FROM bypass WHERE guild_id = ? AND user_id = ?",(guild_id ,user_id ))as cursor :
                return await cursor .fetchone ()is not None

    async def add_user_to_bypass (self ,guild_id ,user_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ("INSERT INTO bypass (guild_id, user_id) VALUES (?, ?)",(guild_id ,user_id ))
            await db .commit ()
        self .forget_filter (guild_id )

    async def remove_user_from_bypass (self ,guild_id ,user_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ("DELETE FROM bypass WHERE guild_id = ? AND user_id = ?",(guild_id ,user_id ))
            await db .commit ()
        self .forget_filter (guild_id )

    async def get_bypassed_users (self ,guild_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            async with db .execute ("SELECT user_id FROM bypass WHERE guild_id = ?",(guild_id ,))as cursor :
                return [row [0 ]async for row in cursor ]

    async def is_role_bypassed (self ,guild_id ,role_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            async with db .execute ("SELECT * FROM bypass_roles WHERE guild_id = ? AND role_id = ?",(guild_id ,role_id ))as cursor :
                return await cursor .fetchone ()is not None

    async def add_role_to_bypass (self ,guild_id ,role_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ("INSERT INTO bypass_roles (guild_id, role_id) VALUES (?, ?)",(guild_id ,role_id ))
            await db .commit ()
        self .forget_filter (guild_id )

    async def remove_role_from_bypass (self ,guild_id ,role_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ("DELETE FROM bypass_roles WHERE guild_id = ? AND role_id = ?",(guild_id ,role_id ))
            await db .commit ()
        self .forget_filter (guild_id )

    async def get_bypassed_roles (self ,guild_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            async with db .execute ("SELECT role_id FROM bypass_roles WHERE guild_id = ?",(guild_id ,))as cursor :
                return [row [0 ]async for row in cursor ]

    async def remove_all_words_from_blacklist (self ,guild_id ):
        async with aiosqlite .connect (DB_PATH )as db :
            await db .execute ("DELETE FROM blacklist WHERE guild_id = ?",(guild_id ,))
            await db .commit ()
        self .forget_filter (guild_id )

    async def get_filter (self ,guild_id ):
        """Words, bypassed users and bypassed roles of a server. Cached: it is read for every message."""
        settings =self .filters .get (guild_id )
        if settings is None :
            changes =self .changes
            settings =(
            await self .get_blacklisted_words (guild_id ),
            set (await self .get_bypassed_users (guild_id )),
            set (await self .get_bypassed_roles (guild_id )),
            )
            if changes ==self .changes :
                self .filters [guild_id ]=settings
        return settings

    def forget_filter (self ,guild_id ):
        """Call after every write, so the next message reads the new settings."""
        self .changes +=1
        self .filters .pop (guild_id ,None )

    @commands .Cog .listener ()
    async def on_message (self ,message ):
        if message .author .bot or message .webhook_id or not message .guild :
            return

        words ,bypassed_users ,bypassed_roles =await self .get_filter (str (message .guild .id ))
        if not words :
            return

        if message .author .guild_permissions .administrator or message .author .id in bypassed_users :
            return

        for role in message .author .roles :
            if role .id in bypassed_roles :
                return

        content =message .content .lower ()
        if any (word in content for word in words ):
            try :
                await message .delete ()
            except discord .NotFound :
                return
            except discord .Forbidden :
                pass
            try :
                await message .channel .send (
                view=V2.simple(f"{message.author.mention} watch your language, your message contains a blacklisted word!"),
                delete_after =3
                )
            except discord .Forbidden :
                pass

    @commands .Cog .listener ()
    async def on_message_edit (self ,before ,after ):
        if before .content !=after .content :
            await self .on_message (after )

    @commands .group (name ="blacklistword",aliases =["blword"],invoke_without_command =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,3 ,commands .BucketType .user )
    async def blacklistword (self ,ctx ):
        commands_list =[
        "➜ `blacklistword add <word>` - Add a word to the blacklist.",
        "➜ `blacklistword remove <word>` - Remove a word from the blacklist.",
        "➜ `blacklistword reset` - Clear all blacklisted words for the guild.",
        "➜ `blacklistword config` - Show the list of blacklisted words for the guild.",
        "➜ `blacklistword bypass add <role>/<user>` - Add a role/user to the bypass list.",
        "➜ `blacklistword bypass remove <role>/<user>` - Remove a role/user from the bypass list.",
        "➜ `blacklistword bypass list` - Show the list of bypassed roles/users."
        ]

        paginator =aegis (
        source =BlacklistWordSource (commands_list ),
        ctx =ctx
        )

        await paginator .paginate ()
    @blacklistword .command (name ="add")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def add (self ,ctx ,word :str ):
        guild_id =str (ctx .guild .id )
        if len (await self .get_blacklisted_words (guild_id ))>=30 :
            await ctx .reply (view=V2.simple("The blacklist is full. Maximum 30 words allowed."))
            return
        if await self .is_word_blacklisted (guild_id ,word .lower ()):
            embed =discord .Embed (title =f"{E.ERROR} Access Denied",
            description =f"`{word}` is already in the blacklist.",
            color =discord .Color .from_rgb (0 ,0 ,0 )
            )
            await ctx.reply(view=V2.embed_to_v2(embed))
            return

        await self .add_word_to_blacklist (guild_id ,word .lower ())
        embed =discord .Embed (title =f"{E.VERIFIED}Success",
        description =f"Added `{word}` to the blacklist.",
        color =discord .Color .from_rgb (0 ,0 ,0 )
        )
        await ctx.reply(view=V2.embed_to_v2(embed))

    @blacklistword .command (name ="remove")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def remove (self ,ctx ,word :str ):
        guild_id =str (ctx .guild .id )
        if not await self .is_word_blacklisted (guild_id ,word .lower ()):
            embed =discord .Embed (description =f"`{word}` is not in the blacklist.",
            color =discord .Color .from_rgb (0 ,0 ,0 )
            )
            await ctx.reply(view=V2.embed_to_v2(embed))
            return

        await self .remove_word_from_blacklist (guild_id ,word .lower ())
        embed =discord .Embed (title =f"{E.VERIFIED}Success",
        description =f"Removed `{word}` from the blacklist.",
        color =discord .Color .from_rgb (0 ,0 ,0 )
        )
        await ctx.reply(view=V2.embed_to_v2(embed))

    @blacklistword .command (name ="reset")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def reset (self ,ctx ):
        guild_id =str (ctx .guild .id )
        words =await self .get_blacklisted_words (guild_id )

        if not words :
            embed =discord .Embed (description ="No words are currently blacklisted.",
            color =discord .Color .from_rgb (0 ,0 ,0 )
            )
            await ctx.reply(view=V2.embed_to_v2(embed))
            return

        await self .remove_all_words_from_blacklist (guild_id )

        embed =discord .Embed (title =f"{E.VERIFIED}Success",
        description ="Cleared all blacklisted words.",
        color =discord .Color .from_rgb (0 ,0 ,0 )
        )
        await ctx.reply(view=V2.embed_to_v2(embed))

    @blacklistword .command (name ="config")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def config (self ,ctx ):
        guild_id =str (ctx .guild .id )
        words =await self .get_blacklisted_words (guild_id )
        if not words :
            embed =discord .Embed (description ="No words are currently blacklisted.",
            color =discord .Color .from_rgb (0 ,0 ,0 )
            )
            await ctx.reply(view=V2.embed_to_v2(embed))
            return

        embed =discord .Embed (
        title =f"{E.BLACKLIST} Blacklisted Words for {ctx.guild.name}",
        description ="\n".join (words ),
        color =discord .Color .from_rgb (0 ,0 ,0 )
        )
        await ctx.reply(view=V2.embed_to_v2(embed))

    @blacklistword .group (name ="bypass",invoke_without_command =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def bypass (self ,ctx ):
        embed =discord .Embed (
        title ="Bypass User Commands",
        description =(
        "➜ `blacklistword bypass add <role>/<user>` - Add a role/user to the bypass list.\n\n"
        "➜ `blacklistword bypass remove <role>/<user>` - Remove a role/user from the bypass list.\n\n"
        "➜ `blacklistword bypass list` - Show the list of bypassed roles/users."
        ),
        color =discord .Color .from_rgb (0 ,0 ,0 )
        )
        await ctx.send(view=V2.embed_to_v2(embed))

    @bypass .command (name ="add")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def bypass_add (self ,ctx ,target :Union [discord .Member ,discord .Role ]):
        guild_id =str (ctx .guild .id )
        if isinstance (target ,discord .Member ):
            if len (await self .get_bypassed_users (guild_id ))>=30 :
                await ctx .reply (view=V2.simple("The bypass list for users is full. Maximum 30 users allowed."))
                return
            if await self .is_user_bypassed (guild_id ,target .id ):
                embed =discord .Embed (
                description =f"{E.ERROR} | `{target}` is already bypassed.",
                color =discord .Color .from_rgb (0 ,0 ,0 )
                )
                await ctx.reply(view=V2.embed_to_v2(embed))
                return
            await self .add_user_to_bypass (guild_id ,target .id )
            embed =discord .Embed (title =f"{E.VERIFIED}Success",
            description =f"Added `{target}` to the bypass list.",
            color =discord .Color .from_rgb (0 ,0 ,0 )
            )
            await ctx.reply(view=V2.embed_to_v2(embed))

        elif isinstance (target ,discord .Role ):
            if len (await self .get_bypassed_roles (guild_id ))>=30 :
                await ctx .reply (view=V2.simple("The bypass list for roles is full. Maximum 30 roles allowed."))
                return
            if await self .is_role_bypassed (guild_id ,target .id ):
                embed =discord .Embed (description =f"`{target}` is already bypassed.",
                color =discord .Color .from_rgb (0 ,0 ,0 )
                )
                await ctx.reply(view=V2.embed_to_v2(embed))
                return
            await self .add_role_to_bypass (guild_id ,target .id )
            embed =discord .Embed (title =f"{E.VERIFIED}Success",
            description =f"Added `{target}` to the bypass list.",
            color =discord .Color .from_rgb (0 ,0 ,0 )
            )
            await ctx.reply(view=V2.embed_to_v2(embed))

    @bypass .command (name ="remove")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def bypass_remove (self ,ctx ,target :Union [discord .Member ,discord .Role ]):
        guild_id =str (ctx .guild .id )
        if isinstance (target ,discord .Member ):
            if not await self .is_user_bypassed (guild_id ,target .id ):
                embed =discord .Embed (description =f"`{target}` is not bypassed.",
                color =discord .Color .from_rgb (0 ,0 ,0 )
                )
                await ctx.reply(view=V2.embed_to_v2(embed))
                return
            await self .remove_user_from_bypass (guild_id ,target .id )
            embed =discord .Embed (title =f"{E.VERIFIED}Success",
            description =f"Removed `{target}` from the bypass list.",
            color =discord .Color .from_rgb (0 ,0 ,0 )
            )
            await ctx.reply(view=V2.embed_to_v2(embed))

        elif isinstance (target ,discord .Role ):
            if not await self .is_role_bypassed (guild_id ,target .id ):
                embed =discord .Embed (description =f"`{target}` is not bypassed.",
                color =discord .Color .from_rgb (0 ,0 ,0 )
                )
                await ctx.reply(view=V2.embed_to_v2(embed))
                return
            await self .remove_role_from_bypass (guild_id ,target .id )
            embed =discord .Embed (title =f"{E.VERIFIED}Success",
            description =f"Removed `{target}` from the bypass list.",
            color =discord .Color .from_rgb (0 ,0 ,0 )
            )
            await ctx.reply(view=V2.embed_to_v2(embed))

    @bypass .command (name ="list")
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,5 ,commands .BucketType .user )
    @commands .has_permissions (administrator =True )
    async def bypass_list (self ,ctx ):
        guild_id =str (ctx .guild .id )
        users =await self .get_bypassed_users (guild_id )
        roles =await self .get_bypassed_roles (guild_id )

        if not users and not roles :
            embed =discord .Embed (description ="No users or roles are currently bypassed.",
            color =discord .Color .from_rgb (0 ,0 ,0 )
            )
            await ctx.send(view=V2.embed_to_v2(embed))
            return

        bypassed_users =[ctx .guild .get_member (user_id )for user_id in users if ctx .guild .get_member (user_id )]
        bypassed_roles =[ctx .guild .get_role (role_id )for role_id in roles if ctx .guild .get_role (role_id )]
        embed =discord .Embed (
        title =f"Bypassed Users and Roles for {ctx.guild.name}",
        color =discord .Color .from_rgb (0 ,0 ,0 )
        )

        if bypassed_users :
            embed .add_field (name ="Users",value =", ".join ([user .name for user in bypassed_users ]),inline =False )

        if bypassed_roles :
            embed .add_field (name ="Roles",value =", ".join ([role .name for role in bypassed_roles ]),inline =False )

        await ctx.send(view=V2.embed_to_v2(embed))
