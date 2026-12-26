import discord
from discord .ext import commands ,tasks
import asyncio
import datetime
import re
from typing import *
from utils .Tools import *
from discord .ui import Button ,View
from typing import Union ,Optional
from typing import Union ,Optional
from io import BytesIO
import requests
import aiohttp
import time
from datetime import datetime ,timezone ,timedelta
from utils.emojis import E
from core.v2 import V2
from utils.logger import logger
from ._shared import open_db ,role_error

time_regex =re .compile (r"(?:(\d{1,5})(h|s|m|d))+?")
time_dict ={"h":3600 ,"s":1 ,"m":60 ,"d":86400 }

def convert (argument ):
  args =argument .strip ().lower ()
  if not re .fullmatch (r"(\d{1,5}[hsmd])+",args ):
    raise commands .BadArgument (f"{argument} is not a valid time! Use 30s, 10m, 2h, 1d or 1h30m")
  matches =re .findall (time_regex ,args )
  time =0
  for key ,value in matches :
    try :
      time +=time_dict [value ]*float (key )
    except KeyError :
      raise commands .BadArgument (
      f"{value} is an invalid time key! h|m|s|d are valid arguments")
    except ValueError :
      raise commands .BadArgument (f"{key} is not a number!")
  return round (time )

class Role (commands .Cog ):

  def __init__ (self ,bot ):
    self .bot =bot
    self .color =0x000000
    self .temp_tasks ={}

  async def cog_load (self ):
    self .restore_task =self .bot .loop .create_task (self .restore_temp_roles ())

  async def cog_unload (self ):
    self .restore_task .cancel ()
    for task in self .temp_tasks .values ():
        task .cancel ()

  async def restore_temp_roles (self ):
    """Pick up temporary roles that were still running when the bot stopped."""
    await self .bot .wait_until_ready ()
    async with open_db ()as db :
        async with db .execute ("SELECT guild_id, user_id, role_id, expires_at FROM temp_roles")as cursor :
            rows =await cursor .fetchall ()
    for row in rows :
        if row [:3 ]not in self .temp_tasks :
            self .schedule_temp_role (*row )

  def schedule_temp_role (self ,guild_id ,user_id ,role_id ,expires_at ):
    key =(guild_id ,user_id ,role_id )
    running =self .temp_tasks .pop (key ,None )
    if running :
        running .cancel ()
    self .temp_tasks [key ]=self .bot .loop .create_task (self .expire_temp_role (key ,expires_at ))

  async def expire_temp_role (self ,key ,expires_at ):
    guild_id ,user_id ,role_id =key
    await asyncio .sleep (max (0 ,expires_at -time .time ()))
    try :
        for wait in (60 ,600 ,3600 ,None ):
            try :
                await self .remove_temp_role (*key )
                async with open_db ()as db :
                    await db .execute ("DELETE FROM temp_roles WHERE guild_id = ? AND user_id = ? AND role_id = ?",key )
                    await db .commit ()
                return
            except Exception as e :
                # The row stays in the table, so the next start tries again as well.
                logger .error ("ROLE",f"Could not remove temporary role {role_id} from {user_id} in {guild_id}: {e}")
            if wait :
                await asyncio .sleep (wait )
    finally :
        if self .temp_tasks .get (key )is asyncio .current_task ():
            del self .temp_tasks [key ]

  async def remove_temp_role (self ,guild_id ,user_id ,role_id ):
    guild =self .bot .get_guild (guild_id )
    if guild is None :
        raise RuntimeError ("server not available")
    role =guild .get_role (role_id )
    if role is None :
        return
    try :
        member =guild .get_member (user_id )or await guild .fetch_member (user_id )
        await member .remove_roles (role ,reason ="Temporary role expired")
    except discord .NotFound :
        pass

  @commands .group (name ="role",invoke_without_command =True )
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,5 ,commands .BucketType .user )
  @commands .has_permissions (manage_roles =True )
  @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
  @commands .guild_only ()
  @top_check ()
  @blacklist_check ()
  async def role (self ,ctx ,member :discord .Member ,*,role :discord .Role ):
    if not ctx .guild .me .guild_permissions .manage_roles :
        return await ctx .send (view=V2.simple(f"{E.WARN} I don't have permission to manage roles!"))

    if role >=ctx .guild .me .top_role :
        error =discord .Embed (
        color =self .color ,
        description ="I can't manage roles for a user with a higher or equal role!"
        )

        error .set_author (name ="Error")
        error .set_footer (text =f"Requested by {ctx.author}",
        icon_url =ctx .author .display_avatar .url )
        return await ctx.send(view=V2.embed_to_v2(error))

    if ctx .author !=ctx .guild .owner and ctx .author .top_role <=member .top_role :
        error =discord .Embed (
        color =self .color ,
        description ="You can't manage roles for a user with a higher or equal role than yours!"
        )
        error .set_author (name ="Access Denied")
        error .set_footer (text =f"Requested by {ctx.author}",
        icon_url =ctx .author .display_avatar .url )
        return await ctx.send(view=V2.embed_to_v2(error))

    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))

    try :
        if role not in member .roles :
            await member .add_roles (role ,reason =f"Role added by {ctx.author} (ID: {ctx.author.id})")
            success =discord .Embed (
            color =self .color ,
            description =f"Successfully **added** role {role.name} to {member.mention}."
            )
            success .set_author (name ="Role Added")
            success .set_footer (text =f"Requested by {ctx.author}",
            icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        else :
            await member .remove_roles (role ,reason =f"Role removed by {ctx.author} (ID: {ctx.author.id})")
            success =discord .Embed (
            color =self .color ,
            description =f"Successfully **removed** role {role.name} from {member.mention}."
            )
            success .set_author (name ="Role Removed")
            success .set_footer (text =f"Requested by {ctx.author}",
            icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        await ctx.send(view=V2.embed_to_v2(success))
    except discord .Forbidden :
        error =discord .Embed (
        color =self .color ,
        description =f"{E.WARN} I don't have permission to manage roles for this user!"
        )
        await ctx.send(view=V2.embed_to_v2(error))
    except discord .HTTPException :
        error =discord .Embed (
        color =self .color ,
        description =f"{E.ERROR} Discord refused to change that role. Please try again later."
        )
        await ctx.send(view=V2.embed_to_v2(error))

  @role .command (help ="Give role to member for particular time")
  @commands .bot_has_permissions (manage_roles =True )
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,7 ,commands .BucketType .user )
  @commands .has_permissions (manage_roles =True )
  @commands .bot_has_permissions (manage_roles =True )
  async def temp (self ,ctx ,role :discord .Role ,time ,*,user :discord .Member ):
    if ctx .author !=ctx .guild .owner and role .position >=ctx .author .top_role .position :
        embed =discord .Embed (
        description =f"You can't manage a role that is higher or equal to your top role!",
        color =self .color
        )
        embed .set_author (name ="Error")
        embed .set_footer (text =f"Requested by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        return await ctx.send(view=V2.embed_to_v2(embed))

    else :
      if role .position >=ctx .guild .me .top_role .position :
        embed1 =discord .Embed (
        description =
        f"{role} is higher than my top role, move my role above {role}.",
        color =self .color )
        embed1 .set_author (name ="Error")
        embed1 .set_footer (text =f"Requested by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        return await ctx.send(view=V2.embed_to_v2(embed1))
    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))
    try :
        seconds =convert (time )
    except commands .BadArgument :
        seconds =0
    if seconds <=0 :
        return await ctx .send (view=V2.simple(f"{E.ERROR} That is not a valid time. Use `30s`, `10m`, `2h`, `1d` or `1h30m`."))
    await user .add_roles (role ,reason =f"Temporary role ({time}) added by {ctx.author} (ID: {ctx.author.id})")
    expires_at =discord .utils .utcnow ().timestamp ()+seconds
    async with open_db ()as db :
        await db .execute ("INSERT OR REPLACE INTO temp_roles (guild_id, user_id, role_id, expires_at) VALUES (?, ?, ?, ?)",(ctx .guild .id ,user .id ,role .id ,expires_at ))
        await db .commit ()
    self .schedule_temp_role (ctx .guild .id ,user .id ,role .id ,expires_at )
    success =discord .Embed (
    description =
    f"Successfully added {role.mention} to {user.mention} for **{time}**.",
    color =self .color )
    success .set_author (name ="Success")
    success .set_footer (text =f"Requested by {ctx.author}",
    icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
    await ctx.send(view=V2.embed_to_v2(success))

  @role .command (help ="Delete a role in the guild")
  @blacklist_check ()
  @ignore_check ()
  @top_check ()
  @commands .cooldown (1 ,7 ,commands .BucketType .user )
  @commands .has_permissions (manage_roles =True )
  @commands .bot_has_permissions (manage_roles =True )
  async def delete (self ,ctx ,*,role :discord .Role ):
    if ctx .author !=ctx .guild .owner and role .position >=ctx .author .top_role .position :
        embed =discord .Embed (
        description =f"You cannot delete a role that is higher or equal to your top role!",
        color =self .color
        )
        embed .set_author (name ="Error")
        embed .set_footer (text =f"Requested by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        return await ctx.send(view=V2.embed_to_v2(embed))

    if role .position >=ctx .guild .me .top_role .position :
        embed =discord .Embed (
        description =f"I cannot delete {role} because it is higher than my top role. Please move my role above {role}.",
        color =self .color
        )
        embed .set_author (name ="Error")
        embed .set_footer (text =f"Requested by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        return await ctx.send(view=V2.embed_to_v2(embed))

    if role .managed or role .is_default ():
        embed =discord .Embed (
        description =f"{role} can't be deleted because Discord or an integration manages it.",
        color =self .color
        )
        embed .set_author (name ="Error")
        embed .set_footer (text =f"Requested by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        return await ctx.send(view=V2.embed_to_v2(embed))

    await role .delete ()

    embed =discord .Embed (
    description =f"Successfully deleted {role}.",
    color =self .color
    )
    embed .set_author (name ="Success")
    embed .set_footer (text =f"Requested by {ctx.author}",
    icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
    await ctx.send(view=V2.embed_to_v2(embed))

  @role .command (help ="Create a role in the guild")
  @blacklist_check ()
  @ignore_check ()
  @top_check ()
  @commands .cooldown (1 ,7 ,commands .BucketType .user )
  @commands .has_permissions (administrator =True )
  @commands .bot_has_permissions (manage_roles =True )
  async def create (self ,ctx ,*,name ):
    embed =discord .Embed (
    description =f"Successfully created a role named {name}.",
    color =self .color
    )
    embed .set_author (name ="Success")
    embed .set_footer (text =f"Requested by {ctx.author}",
    icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
    await ctx .guild .create_role (name =name ,color =discord .Color .default ())
    await ctx.send(view=V2.embed_to_v2(embed))

  @role .command (help ="Renames a role in the server.")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,10 ,commands .BucketType .user )
  @commands .has_permissions (administrator =True )
  @commands .bot_has_permissions (manage_roles =True )
  async def rename (self ,ctx ,role :discord .Role ,*,newname ):

    if ctx .author !=ctx .guild .owner and role .position >=ctx .author .top_role .position :
        embed =discord .Embed (
        description =f"You can't manage the role {role.mention} because it is higher or equal to your top role.",
        color =self .color
        )
        embed .set_author (name ="Error")
        embed .set_footer (text =f"Requested by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        return await ctx.send(view=V2.embed_to_v2(embed))

    if role .position >=ctx .guild .me .top_role .position :
        embed =discord .Embed (
        description =f"I can't manage the role {role.mention} because it is higher than my top role.",
        color =self .color
        )
        embed .set_author (name ="Error")
        embed .set_footer (text =f"Requested by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        return await ctx.send(view=V2.embed_to_v2(embed))

    await role .edit (name =newname )
    embed =discord .Embed (
    description =f"Role {role.name} has been renamed to {newname}.",
    color =self .color
    )
    embed .set_author (name ="Success")
    embed .set_footer (text =f"Requested by {ctx.author}",
    icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
    await ctx.send(view=V2.embed_to_v2(embed))

  @role .command (name ="humans",help ="Gives role to all humans in the guild")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,15 ,commands .BucketType .user )
  @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
  @commands .guild_only ()
  @commands .has_permissions (administrator =True )
  async def role_humans (self ,ctx ,*,role :discord .Role ):
    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))
    if ctx .author ==ctx .guild .owner or ctx .author .top_role .position >ctx .guild .me .top_role .position :
        button =Button (label ="Confirm",
        style =discord .ButtonStyle .green ,
        emoji =E.VERIFIED)
        button1 =Button (label ="Cancel",
        style =discord .ButtonStyle .red ,
        emoji =E.ERROR)

        async def button_callback (interaction :discord .Interaction ):
            count =0
            if interaction .user ==ctx .author :
                problem =role_error (interaction .guild ,interaction .user ,role )
                if problem :
                    await interaction.response.edit_message(content=None, view=V2.simple(f"{E.ERROR} {problem}"))
                elif interaction .guild .me .guild_permissions .manage_roles :
                    embed1 =discord .Embed (
                    color =self .color ,
                    description =f"Assigning {role.mention} to all humans...")
                    await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed1))
                    for member in interaction .guild .members :
                        if not member .bot and role not in member .roles :
                            try :
                                await member .add_roles (role ,reason =f"Role Humans Command Executed By: {ctx.author}")
                                count +=1
                            except Exception as e :
                                print (e )

                    await interaction .channel .send (
                    view=V2.simple(f"{E.VERIFIED} | Successfully assigned {role.mention} to {count} human(s)."))
                else :
                    await interaction.response.edit_message(content=None, view=V2.simple(f'{E.WARN} I am missing the required permissions. Please grant the necessary permissions and try again.'))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        async def button1_callback (interaction :discord .Interaction ):
            if interaction .user ==ctx .author :
                embed2 =discord .Embed (
                color =self .color ,
                description =f"Action cancelled. No humans will be assigned the role {role.mention}.")
                await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed2))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        members_without_role =[member for member in ctx .guild .members if not member .bot and role not in member .roles ]
        if len (members_without_role )==0 :
            return await ctx.reply(view=V2.simple(f'{E.WARN} | All humans already have the {role.mention} role.', color=self.color))
        else :
            embed =discord .Embed (
            color =self .color ,
            description =f"Are you sure you want to assign {role.mention} to {len(members_without_role)} members?")
            view =View ()
            button .callback =button_callback
            button1 .callback =button1_callback
            view .add_item (button )
            view .add_item (button1 )
            await ctx.reply(mention_author=False, view=V2.from_view(embed, view))

    else :
        denied =discord .Embed (title =f"{E.WARN} Access Denied",
        description ="Your role should be above my top role.",
        color =0x000000 )
        denied .set_footer (text =f"“{ctx.command.qualified_name}” Command executed by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        await ctx.send(mention_author=False, view=V2.embed_to_v2(denied))

  @role .command (name ="bots",help ="Gives role to all the bots in the guild")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,10 ,commands .BucketType .user )
  @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
  @commands .guild_only ()
  @commands .has_permissions (administrator =True )
  async def role_bots (self ,ctx ,*,role :discord .Role ):
    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))
    if ctx .author ==ctx .guild .owner or ctx .author .top_role .position >ctx .guild .me .top_role .position :
        button =Button (label ="Confirm",
        style =discord .ButtonStyle .green ,
        emoji =E.VERIFIED)
        button1 =Button (label ="Cancel",
        style =discord .ButtonStyle .red ,
        emoji =E.ERROR)

        async def button_callback (interaction :discord .Interaction ):
            count =0
            if interaction .user ==ctx .author :
                problem =role_error (interaction .guild ,interaction .user ,role )
                if problem :
                    await interaction.response.edit_message(content=None, view=V2.simple(f"{E.ERROR} {problem}"))
                elif interaction .guild .me .guild_permissions .manage_roles :
                    embed1 =discord .Embed (
                    color =self .color ,
                    description =f"Adding {role.mention} to all bots...")
                    await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed1))
                    for member in interaction .guild .members :
                        if member .bot and role not in member .roles :
                            try :
                                await member .add_roles (role ,reason =f"Role Bots Command Executed By: {ctx.author}")
                                count +=1
                            except Exception as e :
                                print (e )

                    await interaction .channel .send (
                    view=V2.simple(f"{E.VERIFIED} | Successfully added {role.mention} to {count} bot(s)."))
                else :
                    await interaction.response.edit_message(content=None, view=V2.simple('I am missing the required permission. Please grant the necessary permissions and try again.'))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        async def button1_callback (interaction :discord .Interaction ):
            if interaction .user ==ctx .author :
                embed2 =discord .Embed (
                color =self .color ,
                description =f"Action cancelled. No bots will be assigned the role {role.mention}.")
                await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed2))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        bots_without_role =[member for member in ctx .guild .members if member .bot and role not in member .roles ]
        if len (bots_without_role )==0 :
            return await ctx.reply(view=V2.simple(f'{E.WARN} | All bots already have the {role.mention} role.', color=self.color))
        else :
            embed =discord .Embed (
            color =self .color ,
            description =f"**Are you sure you want to give {role.mention} to {len(bots_without_role)} bots?**")
            view =View ()
            button .callback =button_callback
            button1 .callback =button1_callback
            view .add_item (button )
            view .add_item (button1 )
            await ctx.reply(mention_author=False, view=V2.from_view(embed, view))

    else :
        denied =discord .Embed (title =f"{E.ERROR} Access Denied",
        description ="Your role should be above my top role.",
        color =0x000000 )
        denied .set_footer (text =f"“{ctx.command.qualified_name}” Command executed by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        await ctx.send(mention_author=False, view=V2.embed_to_v2(denied))

  @role .command (name ="unverified",help ="Gives role to all the unverified members in the guild")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,10 ,commands .BucketType .user )
  @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
  @commands .guild_only ()
  @commands .has_permissions (administrator =True )
  async def role_unverified (self ,ctx ,*,role :discord .Role ):
    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))
    if ctx .author ==ctx .guild .owner or ctx .author .top_role .position >ctx .guild .me .top_role .position :
        button =Button (label ="Confirm",
        style =discord .ButtonStyle .green ,
        emoji =E.VERIFIED)
        button1 =Button (label ="Cancel",
        style =discord .ButtonStyle .red ,
        emoji =E.ERROR)

        async def button_callback (interaction :discord .Interaction ):
            count =0
            if interaction .user ==ctx .author :
                problem =role_error (interaction .guild ,interaction .user ,role )
                if problem :
                    await interaction.response.edit_message(content=None, view=V2.simple(f"{E.ERROR} {problem}"))
                elif interaction .guild .me .guild_permissions .manage_roles :
                    embed1 =discord .Embed (
                    color =self .color ,
                    description =f"Adding {role.mention} to all unverified members.")
                    await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed1))
                    for member in interaction .guild .members :
                        if member .avatar is None and role not in member .roles :
                            try :
                                await member .add_roles (role ,reason =f"Role Unverified Command Executed By: {ctx.author}")
                                count +=1
                            except Exception as e :
                                print (e )

                    await interaction .channel .send (
                    view=V2.simple(f"{E.VERIFIED} | Successfully added {role.mention} to {count} unverified member(s)."))
                else :
                    await interaction.response.edit_message(content=None, view=V2.simple('I am missing the required permission. Please grant the necessary permissions and try again.'))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        async def button1_callback (interaction :discord .Interaction ):
            if interaction .user ==ctx .author :
                embed2 =discord .Embed (
                color =self .color ,
                description =f"Action cancelled. No unverified members will be assigned the role {role.mention}.")
                await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed2))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        embed =discord .Embed (
        color =self .color ,
        description =f'**Are you sure you want to give {role.mention} to all unverified members in this guild?**')
        view =View ()
        button .callback =button_callback
        button1 .callback =button1_callback
        view .add_item (button )
        view .add_item (button1 )
        await ctx.reply(mention_author=False, view=V2.from_view(embed, view))

    else :
        denied =discord .Embed (title =f"{E.ERROR} Access Denied",
        description ="Your role should be above my top role.",
        color =0x000000 )
        denied .set_footer (text =f"“{ctx.command.qualified_name}” Command executed by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        await ctx.send(mention_author=False, view=V2.embed_to_v2(denied))

  @role .command (name ="all",help ="Gives role to all the members in the guild")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,15 ,commands .BucketType .user )
  @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
  @commands .guild_only ()
  @commands .has_permissions (administrator =True )
  async def role_all (self ,ctx ,*,role :discord .Role ):
    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))
    if ctx .author ==ctx .guild .owner or ctx .author .top_role .position >ctx .guild .me .top_role .position :
        button =Button (label ="Confirm",
        style =discord .ButtonStyle .green ,
        emoji =E.VERIFIED)
        button1 =Button (label ="Cancel",
        style =discord .ButtonStyle .red ,
        emoji =E.ERROR)

        async def button_callback (interaction :discord .Interaction ):
            count =0
            if interaction .user ==ctx .author :
                problem =role_error (interaction .guild ,interaction .user ,role )
                if problem :
                    await interaction.response.edit_message(content=None, view=V2.simple(f"{E.ERROR} {problem}"))
                elif interaction .guild .me .guild_permissions .manage_roles :
                    embed1 =discord .Embed (
                    color =self .color ,
                    description =f"Adding {role.mention} to all members.")
                    await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed1))
                    for member in interaction .guild .members :
                        if role not in member .roles :
                            try :
                                await member .add_roles (role ,reason =f"Role All Command Executed By: {ctx.author}")
                                count +=1
                            except Exception as e :
                                print (e )

                    await interaction .channel .send (
                    view=V2.simple(f"{E.VERIFIED} | Successfully added {role.mention} to {count} member(s)."))
                else :
                    await interaction.response.edit_message(content=None, view=V2.simple('I am missing the required permission. Please grant the necessary permissions and try again.'))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        async def button1_callback (interaction :discord .Interaction ):
            if interaction .user ==ctx .author :
                embed2 =discord .Embed (
                color =self .color ,
                description =f"Action cancelled. No members will be assigned the role {role.mention}.")
                await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed2))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        members_without_role =[member for member in ctx .guild .members if role not in member .roles ]
        if len (members_without_role )==0 :
            return await ctx.reply(view=V2.simple(f'{E.WARN} | {role.mention} is already given to all the members of the server.', color=self.color))
        else :
            embed =discord .Embed (
            color =self .color ,
            description =f'**Are you sure you want to give {role.mention} to {len(members_without_role)} members?**')
            view =View ()
            button .callback =button_callback
            button1 .callback =button1_callback
            view .add_item (button )
            view .add_item (button1 )
            await ctx.reply(mention_author=False, view=V2.from_view(embed, view))
    else :
        denied =discord .Embed (title =f"{E.ERROR} Access Denied",
        description ="Your role should be above my top role.",
        color =0x000000 )
        denied .set_footer (text =f"“{ctx.command.qualified_name}” Command executed by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        await ctx.send(mention_author=False, view=V2.embed_to_v2(denied))

  @commands .group (name ="removerole",invoke_without_command =True ,
  aliases =['rrole'],
  help ="remove a role from all members .")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,5 ,commands .BucketType .user )
  @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
  @commands .guild_only ()
  @blacklist_check ()
  @commands .has_permissions (administrator =True )
  async def rrole (self ,ctx ):
    if ctx .subcommand_passed is None :
      await ctx .send_help (ctx .command )
      ctx .command .reset_cooldown (ctx )

  @rrole .command (name ="humans",help ="Removes a role from all the humans in the server.")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,10 ,commands .BucketType .user )
  @commands .has_permissions (administrator =True )
  async def rrole_humans (self ,ctx ,*,role :discord .Role ):
    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))
    if ctx .author ==ctx .guild .owner or ctx .author .top_role .position >ctx .guild .me .top_role .position :
        button =Button (label ="Confirm",
        style =discord .ButtonStyle .green ,
        emoji =E.VERIFIED)
        button1 =Button (label ="Cancel",
        style =discord .ButtonStyle .red ,
        emoji =E.ERROR)

        async def button_callback (interaction :discord .Interaction ):
            count =0
            if interaction .user ==ctx .author :
                problem =role_error (interaction .guild ,interaction .user ,role )
                if problem :
                    await interaction.response.edit_message(content=None, view=V2.simple(f"{E.ERROR} {problem}"))
                elif interaction .guild .me .guild_permissions .manage_roles :
                    embed1 =discord .Embed (
                    color =self .color ,
                    description =f"Removing {role.mention} from all humans.")
                    await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed1))
                    for member in interaction .guild .members :
                        if not member .bot and role in member .roles :
                            try :
                                await member .remove_roles (role ,reason =f"Remove Role Humans Command Executed By: {ctx.author}")
                                count +=1
                            except Exception as e :
                                print (e )

                    await interaction .channel .send (
                    view=V2.simple(f"{E.VERIFIED}| Successfully removed {role.mention} from {count} human(s)."))
                else :
                    await interaction.response.edit_message(content=None, view=V2.simple('I am missing the required permission. Please grant the necessary permissions and try again.'))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        async def button1_callback (interaction :discord .Interaction ):
            if interaction .user ==ctx .author :
                embed2 =discord .Embed (
                color =self .color ,
                description =f"Action cancelled. {role.mention} will not be removed from any humans.")
                await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed2))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        humans_with_role =[member for member in ctx .guild .members if not member .bot and role in member .roles ]
        if len (humans_with_role )==0 :
            return await ctx.reply(view=V2.simple(f'| Already no humans have {role.mention}.', color=self.color))
        else :
            embed =discord .Embed (
            color =self .color ,
            description =f'**Are you sure you want to remove {role.mention} from {len(humans_with_role)} humans in this guild?**')
            view =View ()
            button .callback =button_callback
            button1 .callback =button1_callback
            view .add_item (button )
            view .add_item (button1 )
            await ctx.reply(mention_author=False, view=V2.from_view(embed, view))
    else :
        denied =discord .Embed (title =f"{E.ERROR} Access Denied",
        description ="Your role should be above my top role.",
        color =0x000000 )
        denied .set_footer (text =f"“{ctx.command.qualified_name}” Command executed by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        await ctx.send(mention_author=False, view=V2.embed_to_v2(denied))

  @rrole .command (name ="bots",help ="Removes a role from all the bots in the server.")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,10 ,commands .BucketType .user )
  @commands .has_permissions (administrator =True )
  async def rrole_bots (self ,ctx ,*,role :discord .Role ):
    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))
    if ctx .author ==ctx .guild .owner or ctx .author .top_role .position >ctx .guild .me .top_role .position :
        button =Button (label ="Confirm",
        style =discord .ButtonStyle .green ,
        emoji =E.VERIFIED)
        button1 =Button (label ="Cancel",
        style =discord .ButtonStyle .red ,
        emoji =E.ERROR)

        async def button_callback (interaction :discord .Interaction ):
            count =0
            if interaction .user ==ctx .author :
                problem =role_error (interaction .guild ,interaction .user ,role )
                if problem :
                    await interaction.response.edit_message(content=None, view=V2.simple(f"{E.ERROR} {problem}"))
                elif interaction .guild .me .guild_permissions .manage_roles :
                    embed1 =discord .Embed (
                    color =self .color ,
                    description =f"Removing {role.mention} from all bots...")
                    await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed1))
                    for member in interaction .guild .members :
                        if member .bot and role in member .roles :
                            try :
                                await member .remove_roles (role ,reason =f"Remove Role Bots Command Executed By: {ctx.author}")
                                count +=1
                            except Exception as e :
                                print (e )

                    await interaction .channel .send (
                    view=V2.simple(f"{E.VERIFIED} | Successfully removed {role.mention} from {count} bot(s)."))
                else :
                    await interaction.response.edit_message(content=None, view=V2.simple('I am missing the required permission. Please grant the necessary permissions and try again.'))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        async def button1_callback (interaction :discord .Interaction ):
            if interaction .user ==ctx .author :
                embed2 =discord .Embed (
                color =self .color ,
                description =f"Action cancelled. {role.mention} will not be removed from any bots.")
                await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed2))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        bots_with_role =[member for member in ctx .guild .members if member .bot and role in member .roles ]
        if len (bots_with_role )==0 :
            return await ctx.reply(view=V2.simple(f'| Already no bots have {role.mention}.', color=self.color))
        else :
            embed =discord .Embed (
            color =self .color ,
            description =f'**Are you sure you want to remove {role.mention} from {len(bots_with_role)} bots in this guild?**')
            view =View ()
            button .callback =button_callback
            button1 .callback =button1_callback
            view .add_item (button )
            view .add_item (button1 )
            await ctx.reply(mention_author=False, view=V2.from_view(embed, view))
    else :
        denied =discord .Embed (title =f"{E.ERROR} Access Denied",
        description ="Your role should be above my top role.",
        color =0x000000 )
        denied .set_footer (text =f"“{ctx.command.qualified_name}” Command executed by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        await ctx.send(mention_author=False, view=V2.embed_to_v2(denied))

  @rrole .command (name ="all",help ="Removes a role from all members in the server.")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,10 ,commands .BucketType .user )
  @commands .has_permissions (administrator =True )
  async def rrole_all (self ,ctx ,*,role :discord .Role ):
    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))
    if ctx .author ==ctx .guild .owner or ctx .author .top_role .position >ctx .guild .me .top_role .position :
        button =Button (label ="Confirm",
        style =discord .ButtonStyle .green ,
        emoji =E.VERIFIED)
        button1 =Button (label ="Cancel",
        style =discord .ButtonStyle .red ,
        emoji =E.ERROR)

        async def button_callback (interaction :discord .Interaction ):
            removed_count =0
            if interaction .user ==ctx .author :
                problem =role_error (interaction .guild ,interaction .user ,role )
                if problem :
                    await interaction.response.edit_message(content=None, view=V2.simple(f"{E.ERROR} {problem}"))
                elif interaction .guild .me .guild_permissions .manage_roles :
                    embed1 =discord .Embed (
                    color =self .color ,
                    description =f"Removing {role.mention} from all members.")
                    await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed1))

                    for member in interaction .guild .members :
                        if role in member .roles :
                            try :
                                await member .remove_roles (role ,reason =f"Remove Role All Command Executed By: {ctx.author}")
                                removed_count +=1
                            except Exception as e :
                                print (e )

                    await interaction .channel .send (
                    view=V2.simple(f"{E.VERIFIED}| Successfully removed {role.mention} from {removed_count} member(s)."))
                else :
                    await interaction.response.edit_message(content=None, view=V2.simple('I am missing the required permission. Please grant the necessary permissions and try again.'))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        async def button1_callback (interaction :discord .Interaction ):
            if interaction .user ==ctx .author :
                embed2 =discord .Embed (
                color =self .color ,
                description =f"Action cancelled. {role.mention} will not be removed from anyone.")
                await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed2))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        members_with_role =[member for member in ctx .guild .members if role in member .roles ]
        if len (members_with_role )==0 :
            return await ctx.reply(view=V2.simple(f'| No members currently have {role.mention}.', color=self.color))
        else :
            embed =discord .Embed (
            color =self .color ,
            description =f'**Are you sure you want to remove {role.mention} from {len(members_with_role)} members in this guild?**')
            view =View ()
            button .callback =button_callback
            button1 .callback =button1_callback
            view .add_item (button )
            view .add_item (button1 )
            await ctx.reply(mention_author=False, view=V2.from_view(embed, view))
    else :
        denied =discord .Embed (title =f"{E.ERROR} Access Denied",
        description ="Your role should be above my top role.",
        color =0x000000 )
        denied .set_footer (text =f"“{ctx.command.qualified_name}” Command executed by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        await ctx.send(mention_author=False, view=V2.embed_to_v2(denied))

  @rrole .command (name ="unverified",help ="Removes a role from all the unverified members in the server.")
  @blacklist_check ()
  @ignore_check ()
  @commands .cooldown (1 ,10 ,commands .BucketType .user )
  @commands .has_permissions (administrator =True )
  async def rrole_unverified (self ,ctx ,*,role :discord .Role ):
    problem =role_error (ctx .guild ,ctx .author ,role )
    if problem :
        return await ctx .send (view=V2.simple(f"{E.ERROR} {problem}"))
    if ctx .author ==ctx .guild .owner or ctx .author .top_role .position >ctx .guild .me .top_role .position :
        button =Button (label ="Yes",
        style =discord .ButtonStyle .green ,
        emoji =E.VERIFIED)
        button1 =Button (label ="No",
        style =discord .ButtonStyle .red ,
        emoji =E.ERROR)

        async def button_callback (interaction :discord .Interaction ):
            count =0
            if interaction .user ==ctx .author :
                problem =role_error (interaction .guild ,interaction .user ,role )
                if problem :
                    await interaction.response.edit_message(content=None, view=V2.simple(f"{E.ERROR} {problem}"))
                elif interaction .guild .me .guild_permissions .manage_roles :
                    embed1 =discord .Embed (
                    color =self .color ,
                    description =f"Removing {role.mention} from all unverified members.")
                    await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed1))

                    for member in interaction .guild .members :
                        if member .avatar is None and role in member .roles :
                            try :
                                await member .remove_roles (role ,reason =f"Remove Role Unverified Command Executed By: {ctx.author}")
                                count +=1
                            except Exception as e :
                                print (e )

                    await interaction .channel .send (
                    view=V2.simple(f"{E.VERIFIED} | Successfully removed {role.mention} from {count} unverified member(s)."))
                else :
                    await interaction.response.edit_message(content=None, view=V2.simple('I am missing the required permission. Please grant the necessary permissions and try again.'))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        async def button1_callback (interaction :discord .Interaction ):
            if interaction .user ==ctx .author :
                embed2 =discord .Embed (
                color =self .color ,
                description =f"Action cancelled. {role.mention} will not be removed from any unverified members.")
                await interaction.response.edit_message(content=None, view=V2.embed_to_v2(embed2))
            else :
                await interaction.response.send_message(view=V2.simple('This action is not for you!'), ephemeral=True)

        unverified_members =[member for member in ctx .guild .members if member .avatar is None and role in member .roles ]
        if len (unverified_members )==0 :
            return await ctx.reply(view=V2.simple(f'| Already no unverified members have {role.mention}.', color=self.color))
        else :
            embed =discord .Embed (
            color =self .color ,
            description =f'**Are you sure you want to remove {role.mention} from {len(unverified_members)} unverified members in this guild?**')
            view =View ()
            button .callback =button_callback
            button1 .callback =button1_callback
            view .add_item (button )
            view .add_item (button1 )
            await ctx.reply(mention_author=False, view=V2.from_view(embed, view))
    else :
        denied =discord .Embed (title =f"{E.ERROR} Access Denied",
        description ="Your role should be above my top role.",
        color =0x000000 )
        denied .set_footer (text =f"“{ctx.command.qualified_name}” Command executed by {ctx.author}",
        icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        await ctx.send(mention_author=False, view=V2.embed_to_v2(denied))
