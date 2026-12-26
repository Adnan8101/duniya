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

    @ui .button (label ="Unhide",style =discord .ButtonStyle .success )
    async def unhide (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        try :
            refund =await check_click (interaction ,"unhide","manage_roles",channel =self .channel )
        except Denied as error :
            return await tell (interaction ,str (error ))
        await interaction .response .defer ()
        result =await restore_everyone ([self .channel ],"view_channel",reason =f"Unhide request by {self.author}")
        if result .failed :
            await refund ()
            return await tell (interaction ,f"{E.ERROR} I couldn't change the permissions of {self.channel.mention}.")
        if result .still_closed :
            return await tell (interaction ,STILL_HIDDEN .format (self .channel .mention ))
        await tell (interaction ,f"{self.channel.mention} has been unhidden.")

        embed =discord .Embed (
        description =f"{E.HASHTAG} **Channel**: {self.channel.mention}\n{E.VERIFIED} **Status**: Unhidden\n {E.TEXT} **Reason:** Unhide request by {self.author}",
        color =0x000000
        )
        embed .add_field (name =f"{E.HAMMER} **Moderator:**",value =self .ctx .author .mention ,inline =False )
        embed .set_author (name =f"Successfully Unhidden {self.channel.name}",icon_url ="https://i.ibb.co/TxtQNnyH/2400e46b-9674-4142-b2dc-73244e769c3b.png")
        await self.message.edit(content=None, view=V2.from_view(embed, self))

        for item in self .children :
            if item .label !="Delete":
                item .disabled =True
        await self .message .edit(content=None, view=V2.refresh(self))

    @ui .button (style =discord .ButtonStyle .gray ,emoji =E.DELETE)
    async def delete (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        await interaction .message .delete ()

class Hide (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .color =discord .Color .from_rgb (0 ,0 ,0 )

    @commands .hybrid_command (
    name ="hide",
    help ="Hides a channel from the default role (@everyone).",
    usage ="hide <channel>",
    aliases =["hidechannel"])
    @blacklist_check ()
    @ignore_check ()
    @commands .has_permissions (manage_roles =True )
    @commands .bot_has_permissions (manage_roles =True )
    async def hide_command (self ,ctx ,channel :discord .TextChannel =None ):
        channel =channel or ctx .channel
        if isinstance (channel ,discord .Thread ):
            return await ctx .send (view=V2.simple("Threads can't be hidden. Use this in a channel or mention one."))
        if not await allowed_in (ctx ,channel ,"manage_roles"):
            return await ctx .send (view=V2.simple(f"You need the **Manage Permissions** permission in {channel.mention} to do that."))
        if everyone_lacks (channel ,"view_channel"):
            embed =discord .Embed (
            description =f"**{E.HASHTAG} Channel**: {channel.mention}\n{E.VERIFIED} **Status**: Already Hidden",
            color =self .color
            )
            embed .set_author (name =f"{channel.name} is Already Hidden",icon_url ="https://i.ibb.co/TxtQNnyH/2400e46b-9674-4142-b2dc-73244e769c3b.png")
            embed .set_footer (text =f"Requested by {ctx.author}",icon_url =ctx .author .display_avatar .url )
            view =HideUnhideView (channel =channel ,author =ctx .author ,ctx =ctx )
            message =await ctx.send(view=V2.from_view(embed, view))
            view .message =message
            return

        result =await deny_everyone ([channel ],"view_channel",reason =f"Hide request by {ctx.author}")
        if result .failed :
            return await ctx .send (view=V2.simple(f"{E.ERROR} I couldn't change the permissions of {channel.mention}."))

        embed =discord .Embed (
        description =f"{E.HASHTAG} **Channel**: {channel.mention}\n{E.VERIFIED} **Status**: Hidden\n{E.TEXT} **Reason:** Hide request by {ctx.author}",
        color =self .color
        )
        embed .add_field (name =f"{E.HAMMER} **Moderator:**",value =ctx .author .mention ,inline =False )
        embed .set_author (name =f"Successfully Hidden {channel.name}",icon_url ="https://i.ibb.co/TxtQNnyH/2400e46b-9674-4142-b2dc-73244e769c3b.png")
        embed .set_footer (text =f"Requested by {ctx.author}",icon_url =ctx .author .display_avatar .url )
        view =HideUnhideView (channel =channel ,author =ctx .author ,ctx =ctx )
        message =await ctx.send(view=V2.from_view(embed, view))
        view .message =message
