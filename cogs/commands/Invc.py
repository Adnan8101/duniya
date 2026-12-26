import discord
from discord .ext import commands
import aiosqlite
import asyncio
from utils.emojis import E
from utils .Tools import *
from core.v2 import V2

class Invcrole (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .db_path ='db/invc.db'
        self .bot .loop .create_task (self .create_table ())

    async def create_table (self ):
        async with aiosqlite .connect (self .db_path )as db :
            await db .execute ('''
                CREATE TABLE IF NOT EXISTS vcroles (
                    guild_id INTEGER PRIMARY KEY,
                    role_id INTEGER NOT NULL
                )
            ''')
            await db .commit ()

    @commands .group (name ='vcrole',help ="Vcrole Setup commands",invoke_without_command =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (administrator =True )
    async def vcrole (self ,ctx ):
        if ctx .subcommand_passed is None :
            await ctx .send_help (ctx .command )
            ctx .command .reset_cooldown (ctx )

    @vcrole .command (name ='add',help ="Adds a role to the vcrole list")
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (administrator =True )
    async def add (self ,ctx ,role :discord .Role ):
        if role >= ctx.author.top_role and ctx.author != ctx.guild.owner:
            embed = discord.Embed(title=f"{E.WARN} Access Denied", description=f"You cannot add a role that is higher or equal to your own top role.", color=0x000000)
            return await ctx.reply(view=V2.embed_to_v2(embed))
        if role >= ctx.guild.me.top_role:
            embed = discord.Embed(title=f"{E.WARN} Access Denied", description=f"I cannot assign {role.mention} because it is higher or equal to my own top role.", color=0x000000)
            return await ctx.reply(view=V2.embed_to_v2(embed))
        if role.is_bot_managed() or role.is_integration() or role.is_premium_subscriber():
            embed = discord.Embed(title=f"{E.WARN} Access Denied", description=f"You cannot use integrated/managed roles as VC roles.", color=0x000000)
            return await ctx.reply(view=V2.embed_to_v2(embed))

        async with aiosqlite .connect (self .db_path )as db :
            async with db .execute ('SELECT role_id FROM vcroles WHERE guild_id = ?',(ctx .guild .id ,))as cursor :
                row =await cursor .fetchone ()
                current =ctx .guild .get_role (row [0 ])if row else None
                if current :
                    embed =discord .Embed (title =f"{E.WARN} Access Denied",
                    description =f"VC role is already set in this guild with the role {current.mention}.\nPlease **remove** it to add another one.",color =0x000000 )
                    await ctx.reply(view=V2.embed_to_v2(embed))
                    return
            await db .execute ('INSERT OR REPLACE INTO vcroles (guild_id, role_id) VALUES (?, ?)',(ctx .guild .id ,role .id ))
            await db .commit ()
            embed =discord .Embed (title =f"{E.VERIFIED}Success",
            description =f"VC role {role.mention} added for this guild.",color =0x000000 )
            await ctx.reply(view=V2.embed_to_v2(embed))

    @vcrole .command (name ='remove',aliases =["reset"],help ="Removes the role from vcrole list")
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (administrator =True )
    async def remove (self ,ctx ,role :discord .Role =None ):
        async with aiosqlite .connect (self .db_path )as db :
            async with db .execute ('SELECT role_id FROM vcroles WHERE guild_id = ?',(ctx .guild .id ,))as cursor :
                row =await cursor .fetchone ()
                if not row or (role and role .id !=row [0 ]):
                    embed =discord .Embed (description ="Given role is not set in VC role."if role else "VC role is not set in this guild.",color =0x000000 )
                    await ctx.send(view=V2.embed_to_v2(embed))
                    return
            # Without an argument the configured role is removed, even if it was deleted on Discord.
            role =role or ctx .guild .get_role (row [0 ])
            await db .execute ('DELETE FROM vcroles WHERE guild_id = ?',(ctx .guild .id ,))
            await db .commit ()
            embed =discord .Embed (title =f"{E.VERIFIED}Success",
            description =f"VC role {role.mention if role else '(deleted role)'} removed for this guild.",color =0x000000 )
            await ctx.send(view=V2.embed_to_v2(embed))

    @vcrole .command (name ='config',aliases =['view','show'],help ="Shows the Current vcrole in this Guild")
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (administrator =True )
    async def config (self ,ctx ):
        async with aiosqlite .connect (self .db_path )as db :
            async with db .execute ('SELECT role_id FROM vcroles WHERE guild_id = ?',(ctx .guild .id ,))as cursor :
                row =await cursor .fetchone ()
                if not row :
                    embed =discord .Embed (description ="VC role is not set in this guild.",color =0x000000 )
                    await ctx.send(view=V2.embed_to_v2(embed))
                    return
                role =ctx .guild .get_role (row [0 ])
                if not role :
                    embed =discord .Embed (description ="The configured VC role was deleted. Use `vcrole add <role>` to set a new one or `vcrole remove` to clear it.",color =0x000000 )
                    await ctx.send(view=V2.embed_to_v2(embed))
                    return
                embed =discord .Embed (title ="VC Role Configuration",
                description =f"Current VC role in this guild is {role.mention}.",color =0x000000 )
                embed .set_footer (text ="Make sure to place My role above Vc role")
                await ctx.send(view=V2.embed_to_v2(embed))

    @commands .Cog .listener ()
    async def on_voice_state_update (self ,member ,before ,after ):
        try :
            async with aiosqlite .connect (self .db_path )as db :
                async with db .execute ('SELECT role_id FROM vcroles WHERE guild_id = ?',(member .guild .id ,))as cursor :
                    row =await cursor .fetchone ()
                    if not row :
                        return
                    role =member .guild .get_role (row [0 ])
                    if not role :
                        return

                    if after .channel and role not in member .roles :
                        await self .add_role_with_retry (member ,role ,reason ="Member joined VC | VC role")
                    elif not after .channel and role in member .roles :
                        await self .remove_role_with_retry (member ,role ,reason ="Member left VC | VC role")
        except discord .Forbidden :
            print (f"Bot lacks permissions to maange role in a guild during Invc Event .")
        except Exception as e :
            print (f"Error in on_voice_state_update: {e}")

    async def add_role_with_retry (self ,member ,role ,reason ,retries =5 ):
        attempt =0
        while attempt <retries :
            try :
                await member .add_roles (role ,reason =reason )
                break
            except discord .errors .RateLimited as e :
                retry_after =e .retry_after if hasattr (e ,'retry_after')else 1
                await asyncio .sleep (retry_after )
            except discord .HTTPException as e :
                print (f"Error adding role: {e}")
                break
            attempt +=1

    async def remove_role_with_retry (self ,member ,role ,reason ,retries =5 ):
        attempt =0
        while attempt <retries :
            try :
                await member .remove_roles (role ,reason =reason )
                break
            except discord .errors .RateLimited as e :
                retry_after =e .retry_after if hasattr (e ,'retry_after')else 1
                await asyncio .sleep (retry_after )
            except discord .HTTPException as e :
                print (f"Error removing role: {e}")
                break
            attempt +=1
