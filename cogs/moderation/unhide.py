import discord
from discord .ext import commands
from discord import ui
from utils.emojis import E
from utils .Tools import *
from core.v2 import V2
from ._shared import Denied ,allowed_in ,check_click ,deny_everyone ,everyone_lacks ,restore_everyone ,tell

STILL_HIDDEN ="{} has no @everyone restriction of its own, but the server's @everyone role lacks **View Channels**, so it stays hidden. Allow it for a role in the channel settings to open it."

class HideUnhideView (ui .View ):
    def __init__ (self ,channel ,author ,ctx ):
        super ().__init__ (timeout =120 )
        self .channel =channel
        self .author =author
        self .ctx =ctx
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

    @ui .button (label ="Hide",style =discord .ButtonStyle .danger )
    async def hide (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        try :
            refund =await check_click (interaction ,"hide","manage_roles",channel =self .channel )
        except Denied as error :
            return await tell (interaction ,str (error ))
        await interaction .response .defer ()
        result =await deny_everyone ([self .channel ],"view_channel",reason =f"Hide request by {self.author}")
        if result .failed :
            await refund ()
            return await tell (interaction ,f"{E.ERROR} I couldn't change the permissions of {self.channel.mention}.")
        await tell (interaction ,f"{self.channel.mention} has been hidden.")

        embed =discord .Embed (
        description =f" **Channel**: {self.channel.mention}\n **Status**: Hidden\n**Reason:** Hide request by {self.author}",
        color =0x000000
        )
        embed .add_field (name =" **Moderator:**",value =self .ctx .author .mention ,inline =False )
        embed .set_author (name =f"Successfully Hidden {self.channel.name}")
        await self.message.edit(content=None, view=V2.from_view(embed, self))

        for item in self .children :
            if item .label !="Delete":
                item .disabled =True
        await self .message .edit(content=None, view=V2.refresh(self))

    @ui .button (style =discord .ButtonStyle .gray ,emoji =E.DELETE)
    async def delete (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        await interaction .message .delete ()

class Unhide (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .color =discord .Color .from_rgb (0 ,0 ,0 )

    @commands .hybrid_command (
    name ="unhide",
    help ="Unhides a channel to allow the default role (@everyone) to read messages.",
    usage ="unhide <channel>",
    aliases =["unhidechannel"])
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (manage_roles =True )
    @commands .bot_has_permissions (manage_roles =True )
    async def unhide_command (self ,ctx ,channel :discord .TextChannel =None ):
        channel =channel or ctx .channel
        if isinstance (channel ,discord .Thread ):
            return await ctx .send (view=V2.simple("Threads can't be unhidden. Use this in a channel or mention one."))
        if not await allowed_in (ctx ,channel ,"manage_roles"):
            return await ctx .send (view=V2.simple(f"You need the **Manage Permissions** permission in {channel.mention} to do that."))
        if not everyone_lacks (channel ,"view_channel"):
            embed =discord .Embed (
            description =f"** Channel**: {channel.mention}\n **Status**: Already Unhidden",
            color =self .color
            )
            embed .set_author (name =f"{channel.name} is Already Unhidden")
            embed .set_footer (text =f"Requested by {ctx.author}",icon_url =ctx .author .display_avatar .url )
            view =HideUnhideView (channel =channel ,author =ctx .author ,ctx =ctx )
            message =await ctx.send(view=V2.from_view(embed, view))
            view .message =message
            return

        result =await restore_everyone ([channel ],"view_channel",reason =f"Unhide request by {ctx.author}")
        if result .failed :
            return await ctx .send (view=V2.simple(f"{E.ERROR} I couldn't change the permissions of {channel.mention}."))
        if result .still_closed :
            return await ctx .send (view=V2.simple(STILL_HIDDEN .format (channel .mention )))

        embed =discord .Embed (
        description =f" **Channel**: {channel.mention}\n< **Status**: Unhidden\n **Reason:** Unhide request by {ctx.author}",
        color =self .color
        )
        embed .add_field (name =" **Moderator:**",value =ctx .author .mention ,inline =False )
        embed .set_author (name =f"Successfully Unhidden {channel.name}")
        embed .set_footer (text =f"Requested by {ctx.author}",icon_url =ctx .author .display_avatar .url )
        view =HideUnhideView (channel =channel ,author =ctx .author ,ctx =ctx )
        message =await ctx.send(view=V2.from_view(embed, view))
        view .message =message
