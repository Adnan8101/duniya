import discord
from discord .ext import commands
from discord import ui
import re
from utils .Tools import *
from datetime import timedelta
from utils.emojis import E, emoji_url
from core.v2 import V2
from ._shared import Denied ,audit_reason ,check_click ,rank_error ,send_dm ,tell

class MuteUnmuteView (ui .View ):
    def __init__ (self ,user ,author ):
        super ().__init__ (timeout =120 )
        self .user =user
        self .author =author
        self .message =None

    async def interaction_check (self ,interaction :discord .Interaction )->bool :
        if interaction .user !=self .author :
            await interaction .response .send_message (view=V2.simple("You are not allowed to interact with this!"),ephemeral =True )
            return False
        return True

    async def on_timeout (self ):
        for item in self .children :
            if item .label !="Delete":
                item .disabled =True
        if self .message :
            try :
                await self .message .edit(content=None, view=V2.refresh(self))
            except Exception as e :
                pass

    @ui .button (label ="Add Timeout",style =discord .ButtonStyle .danger )
    async def mute (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        modal =MuteReasonModal (user =self .user ,author =self .author ,view =self )
        await interaction .response .send_modal (modal )

    @ui .button (style =discord .ButtonStyle .gray ,emoji =E.DELETE)
    async def delete (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        await interaction .message .delete ()

class MuteReasonModal (ui .Modal ):
    def __init__ (self ,user ,author ,view ):
        super ().__init__ (title ="Mute Information")
        self .user =user
        self .author =author
        self .view =view
        self .time_input =ui .TextInput (label ="Duration (m/h/d)",placeholder ="Leave blank for default 24h",required =False ,max_length =5 )
        self .reason_input =ui .TextInput (label ="Reason",placeholder ="Provide a reason or leave it blank.",required =False ,max_length =2000 ,style =discord .TextStyle .paragraph )
        self .add_item (self .time_input )
        self .add_item (self .reason_input )

    async def on_submit (self ,interaction :discord .Interaction ):
        reason =self .reason_input .value or "No reason provided"
        time_str =self .time_input .value or "24h"
        time_seconds =self .parse_duration (time_str )

        if time_seconds is None :
            await interaction .response .send_message (view=V2.simple("Invalid time format! Please provide in m (minutes), h (hours), or d (days), up to 28 days."),ephemeral =True )
            return
        if time_str .strip ().isdigit ():
            time_str =f"{time_str.strip()}m"

        # Same rules as the mute command, checked now: ranks may have changed since the card was sent.
        member =interaction .guild .get_member (self .user .id )
        problem =rank_error (interaction .guild ,interaction .user ,member ,"timeout")if member else "That user is not in this server any more."
        if problem :
            return await tell (interaction ,f"{E.ERROR} {problem}")
        try :
            refund =await check_click (interaction ,"mute","moderate_members")
        except Denied as error :
            return await tell (interaction ,str (error ))
        await interaction .response .defer ()

        try :
            await member .edit (timed_out_until =discord .utils .utcnow ()+timedelta (seconds =time_seconds ),reason =audit_reason (f"Muted by {self.author} for {time_str}. Reason: {reason}"))
        except discord .HTTPException :
            await refund ()
            return await tell (interaction ,f"{E.ERROR} I couldn't timeout that user. Check my **Moderate Members** permission and role position.")

        dm =await send_dm (self .user ,f"{E.WARN} You have been muted in **{interaction.guild.name}** for {time_str}. Reason: {reason}")
        dm_status ="Yes"if dm else "No"

        success_embed =discord .Embed (
        description =f"** Target User:** [{self.user}](https://discord.com/users/{self.user.id})\n**User Mention:** {self.user.mention}\n**Reason:** {reason}\n **DM Sent:** {dm_status}",
        color =discord .Color .red ()
        )
        success_embed .set_author (name =f"Muted {self.user.name}",icon_url =self .user .avatar .url if self .user .avatar else self .user .default_avatar .url )
        success_embed .add_field (name =" Moderator:",value =self .author .mention ,inline =False )
        success_embed .add_field (name ="Duration",value =f"{time_str}",inline =False )
        success_embed .set_footer (text =f"Requested by {self.author}",icon_url =self .author .avatar .url if self .author .avatar else self .author .default_avatar .url )
        success_embed .timestamp =discord .utils .utcnow ()

        for item in self .view .children :
            if item .label !="Delete":
                item .disabled =True
        await interaction.edit_original_response(content=None, view=V2.from_view(success_embed, self.view))

    def parse_duration (self ,duration_str :str )->int :
        """Seconds, or None if it can't be read or is over Discord's 28 days. No unit means minutes."""
        match =re .fullmatch (r"(\d+)\s*([mhd]?)",duration_str .strip ().lower ())
        if not match :
            return None
        seconds =int (match .group (1 ))*{"":60 ,"m":60 ,"h":3600 ,"d":86400 }[match .group (2 )]
        return seconds if 0 <seconds <=28 *86400 else None

class Unmute (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .color =discord .Color .from_rgb (0 ,0 ,0 )

    def get_user_avatar (self ,user ):
        return user .avatar .url if user .avatar else user .default_avatar .url

    @commands .hybrid_command (
    name ="unmute",
    help ="Unmutes a user from the Server",
    usage ="unmute <member>",
    aliases =["untimeout"])
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,10 ,commands .BucketType .member )
    @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
    @commands .guild_only ()
    @commands .has_permissions (moderate_members =True )
    @commands .bot_has_permissions (moderate_members =True )
    async def unmute (self ,ctx ,user :discord .Member ):
        if not user .timed_out_until or user .timed_out_until <=discord .utils .utcnow ():
            embed =discord .Embed (description ="**Requested User is not muted in this server.**",color =self .color )
            embed .add_field (name ="__Mute__:",value ="Click on the `Add Timeout` button to mute the mentioned user.")
            embed .set_author (name =f"{user.name} is Not Muted!",icon_url =self .get_user_avatar (user ))
            embed .set_footer (text =f"Requested by {ctx.author}",icon_url =self .get_user_avatar (ctx .author ))
            view =MuteUnmuteView (user =user ,author =ctx .author )
            message =await ctx.send(view=V2.from_view(embed, view))
            view .message =message
            return

        try :
            await user .edit (timed_out_until =None )

            try :
                await user .send (view=V2.simple(f"{E.VERIFIED} You have been unmuted in **{ctx.guild.name}**."))
                dm_status ="Yes"
            except discord .Forbidden :
                dm_status ="No"
            except discord .HTTPException :
                dm_status ="No"

        except discord .Forbidden :
            error =discord .Embed (color =self .color ,description ="I can't unmute a user with higher permissions!")
            error .set_footer (text =f"Requested by {ctx.author}",icon_url =self .get_user_avatar (ctx .author ))
            error .set_author (name ="Error Unmuting User",icon_url =emoji_url(E.ERROR))
            return await ctx.send(view=V2.embed_to_v2(error))

        embed =discord .Embed (
        description =f"** Target User:** [{user}](https://discord.com/users/{user.id})\n** User Mention:** {user.mention}\n**DM Sent:** {dm_status}",
        color =self .color
        )
        embed .set_author (name =f"Successfully Unmuted {user.name}",icon_url =self .get_user_avatar (user ))
        embed .add_field (name =" Moderator:",value =ctx .author .mention ,inline =False )
        embed .set_footer (text =f"Requested by {ctx.author}",icon_url =self .get_user_avatar (ctx .author ))
        embed .timestamp =discord .utils .utcnow ()

        view =MuteUnmuteView (user =user ,author =ctx .author )
        message =await ctx.send(view=V2.from_view(embed, view))
        view .message =message
