import discord
import logging
import traceback
import os
import aiohttp
from datetime import datetime, timezone, timedelta
from discord import app_commands
from discord .ext import commands
from core import Bot ,Cog ,Context
from utils.logger import logger as custom_logger
from utils.modrole import ModroleLimitReached ,ModroleAccessDenied ,format_duration
from core.v2 import V2
from utils.emojis import E, emoji_url
from utils.config import OWNER_IDS
from db.adminlock_db import adminlock_db

logger =logging .getLogger (__name__ )
if not logger .handlers :
    _log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'logs')
    os.makedirs(_log_dir, exist_ok=True)
    handler =logging .FileHandler (os.path.join(_log_dir, 'bot_errors.log'))
    handler .setLevel (logging .ERROR )
    formatter =logging .Formatter ('%(asctime)s %(levelname)s:%(message)s')
    handler .setFormatter (formatter )
    logger .addHandler (handler )
    logger .setLevel (logging .ERROR )

discord_logger =logging .getLogger ('discord')
class CheckFailureFilter (logging .Filter ):
    def filter (self ,record ):
        # A failed check is an expected answer to the user. Everything else must stay visible.
        return 'check functions for command'not in record .getMessage ().lower ()

discord_logger .addFilter (CheckFailureFilter ())
for handler in discord_logger .handlers :
    handler .addFilter (CheckFailureFilter ())

commands_logger =logging .getLogger ('discord.ext.commands')
commands_logger .addFilter (CheckFailureFilter ())
for handler in commands_logger .handlers :
    handler .addFilter (CheckFailureFilter ())

# Answers to what the user typed or may not do. Not worth a log entry.
EXPECTED_ERRORS =(
commands .CheckFailure ,app_commands .CheckFailure ,commands .UserInputError ,app_commands .TransformerError ,
commands .CommandOnCooldown ,commands .MaxConcurrencyReached ,commands .DisabledCommand ,
)

class Errors (Cog ):
    def __init__ (self ,client :Bot ):
        self .client =client

    @staticmethod
    def _utc_to_ist(dt):
        ist_offset = timedelta(hours=5, minutes=30)
        return dt.replace(tzinfo=timezone.utc).astimezone(timezone(ist_offset))

    async def _log_error_to_webhook(self, ctx, error):
        webhook_url = os.getenv("WEBHOOK_URL")
        if not webhook_url or ctx.guild is None:
            return
        try:
            async with aiohttp.ClientSession() as session:
                webhook = discord.Webhook.from_url(webhook_url, session=session)
                avatar_url = ctx.author.avatar.url if ctx.author.avatar else ctx.author.default_avatar.url
                current_time = self._utc_to_ist(discord.utils.utcnow())
                error_type = type(error).__name__
                error_message = str(error)
                command_name = ctx.command.qualified_name if ctx.command else "Unknown"

                container = discord.ui.Container(accent_color=None)
                container.add_item(discord.ui.TextDisplay(f"# \u274c Error: {error_type}"))
                container.add_item(discord.ui.Separator())
                error_details = (
                    f"{E.BULLET} **Command:** {command_name}\n"
                    f"{E.BULLET} **Error Type:** {error_type}\n"
                    f"{E.BULLET} **Error Message:** {error_message}\n"
                    f"{E.BULLET} **Guild:** {ctx.guild.name} ({ctx.guild.id})\n"
                    f"{E.HASHTAG} **Channel:** {ctx.channel.name} ({ctx.channel.id})\n"
                    f"{E.BULLET} **User:** [{ctx.author}](https://discord.com/users/{ctx.author.id}) ({ctx.author.id})"
                )
                container.add_item(
                    discord.ui.Section(
                        discord.ui.TextDisplay(error_details),
                        accessory=discord.ui.Thumbnail(avatar_url)
                    )
                )
                container.add_item(discord.ui.Separator())
                container.add_item(discord.ui.TextDisplay(f"**Error occurred at {current_time.strftime('%I:%M %p IST')}**"))
                view = discord.ui.LayoutView()
                view.add_item(container)
                await webhook.send(view=view)
        except Exception:
            pass

    @commands .Cog .listener ()
    async def on_error (self ,event ,*args ,**kwargs ):
        custom_logger .error ("EVENT", f"Error in event {event}: {traceback.format_exc()}")

    async def cog_load (self ):
        custom_logger .info ("INIT", "Error handling cog loaded successfully")

    async def _is_silent (self ,ctx ):
        """True when the bot must not answer a failed check: blacklisted, ignored or already answered."""
        if ctx .author .id not in OWNER_IDS and await adminlock_db .is_locked ():
            return True  # the maintenance check has already answered
        for check in ctx .command .checks :
            if self ._check_name (check )in ('blacklist_check','ignore_check')and not await check (ctx ):
                return True
        return False

    @staticmethod
    def _check_name (check ):
        return getattr (check ,'__qualname__','').split ('.')[0 ]

    @commands .Cog .listener ()
    async def on_command_error (self ,ctx :Context ,error ):
        if ctx .command is None :
            return

        if getattr (ctx ,'_error_answered',False ):
            return
        ctx ._error_answered =True

        try :

            # A slash command wraps the real error twice: HybridCommandError, then CommandInvokeError.
            if isinstance (error ,commands .HybridCommandError ):
                error =error .original
            if isinstance (error ,(commands .CommandInvokeError ,app_commands .CommandInvokeError )):
                error =error .original

            if isinstance (error ,(commands .CheckFailure ,app_commands .CheckFailure ))and await self ._is_silent (ctx ):
                return

            if isinstance (error ,ModroleAccessDenied ):
                await ctx .reply (view =V2 .simple (f"{E.ERROR} {error}",title ="Access Denied"),
                allowed_mentions =discord .AllowedMentions .none ())
                return

            if isinstance (error ,ModroleLimitReached ):
                await ctx .reply (view =V2 .simple (
                    f"{E.CLOCK} You've reached your Modrole limit for `{error.command_name}` "
                    f"(**{error.limit.describe()}**).\nTry again in **{format_duration(max(1, error.retry_after))}**.",
                    title ="Action Limit Reached",
                ))
                return

            if not isinstance (error ,EXPECTED_ERRORS ):
                logger .error (f"Error in command {ctx.command} invoked by {ctx.author} ({ctx.author.id}): {error}",
                exc_info =(type (error ),error ,error .__traceback__ ))
                await self._log_error_to_webhook(ctx, error)

            if isinstance (error ,commands .MissingRequiredArgument ):
                await ctx .send_help (ctx .command )
                ctx .command .reset_cooldown (ctx )
                return

            if isinstance (error ,commands .NoPrivateMessage ):
                embed =discord .Embed (
                color =0x000000 ,
                description ="You can't use my commands in DMs."
                )
                embed .set_author (
                name =ctx .author ,
                icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url
                )
                embed .set_thumbnail (
                url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url
                )
                await ctx.reply(delete_after=20, view=V2.embed_to_v2(embed))
                return

            if isinstance (error ,commands .TooManyArguments ):
                await ctx .send_help (ctx .command )
                ctx .command .reset_cooldown (ctx )
                return

            if isinstance (error ,commands .CommandOnCooldown ):
                from discord import ui

                view = ui.LayoutView()
                container = ui.Container(accent_color=None)
                container.add_item(ui.TextDisplay("# ⏰ Cooldown"))
                container.add_item(ui.Separator())
                container.add_item(ui.TextDisplay(f"{ctx.author.mention} Whoa, slow down there! You can run the command again in **{error.retry_after:.2f}** seconds."))
                container.add_item(ui.Separator())
                container.add_item(ui.TextDisplay(f'Requested by [{ctx.author.display_name}](https://discord.com/users/{ctx.author.id})'))
                view.add_item(container)

                await ctx .reply (view=view ,delete_after =10 )
                return

            if isinstance (error ,commands .MaxConcurrencyReached ):
                embed =discord .Embed (
                color =0x000000 ,
                description =f"{ctx.author.mention} This command is already in progress. Please let it finish and try again afterward."
                )
                embed .set_author (name ="Command in Progress",icon_url =self .client .user .display_avatar .url )
                embed .set_thumbnail (url =emoji_url(E.ERROR))
                embed .set_footer (
                text =f"Requested by {ctx.author}",
                icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url
                )
                await ctx.reply(delete_after=10, view=V2.embed_to_v2(embed))
                ctx .command .reset_cooldown (ctx )
                return

            if isinstance (error ,commands .MissingPermissions ):
                missing =[perm .replace ("_"," ").replace ("guild","server").title ()for perm in error .missing_permissions ]
                fmt ="{}, and {}".format (", ".join (missing [:-1 ]),missing [-1 ])if len (missing )>2 else " and ".join (missing )
                embed =discord .Embed (
                color =0x000000 ,
                description =f"You lack the **{fmt}** permission(s) to run the **{ctx.command.name}** command!"
                )
                embed .set_author (name ="Missing Permissions",icon_url =self .client .user .display_avatar .url )
                embed .set_thumbnail (url =emoji_url(E.ERROR))
                embed .set_footer (
                text =f"Requested by {ctx.author}",
                icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url
                )
                await ctx.reply(delete_after=10, view=V2.embed_to_v2(embed))
                ctx .command .reset_cooldown (ctx )
                return

            if isinstance (error ,(commands .UserInputError ,app_commands .TransformerError )):
                await ctx .send_help (ctx .command )
                ctx .command .reset_cooldown (ctx )
                return

            if isinstance (error ,commands .BotMissingPermissions ):
                missing =[perm .replace ("_"," ").replace ("guild","server").title ()for perm in error .missing_permissions ]
                fmt ="{}, and {}".format (", ".join (missing [:-1 ]),missing [-1 ])if len (missing )>2 else " and ".join (missing )
                embed =discord .Embed (
                color =0x000000 ,
                description =f"I need the **{fmt}** permission(s) to run the **{ctx.command.qualified_name}** command!"
                )
                embed .set_author (name ="Bot Missing Permissions",icon_url =self .client .user .display_avatar .url )
                embed .set_thumbnail (url =emoji_url(E.ERROR))
                embed .set_footer (
                text =f"Requested by {ctx.author}",
                icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url
                )
                await ctx.reply(delete_after=10, view=V2.embed_to_v2(embed))
                return

            if isinstance (error ,(commands .CheckFailure ,app_commands .CheckFailure )):
                checks ={self ._check_name (check )for check in ctx .command .checks }
                if 'top_check'in checks :
                    return  # has already answered
                if isinstance (error ,commands .NotOwner )or checks &{'is_owner_or_staff','<lambda>'}:
                    message = f"{ctx.author.mention} You are **not registered** as a bot owner.\n\nAdd your Discord ID to `OWNER_IDS` in the `.env` file and **restart** the bot."
                else:
                    message = f"{ctx.author.mention} You don't have permission to use this command."
                embed = discord.Embed(color=0x000000, description=message)
                embed.set_author(name="Access Denied", icon_url=self.client.user.display_avatar.url)
                await ctx.reply(view=V2.embed_to_v2(embed))
                return

            if isinstance (error ,commands .DisabledCommand ):
                await ctx.reply(view=V2.simple(f"{E.ERROR} This command is currently disabled."), delete_after=10)
                return

            if isinstance (error ,discord .Forbidden ):
                embed =discord .Embed (
                color =0x000000 ,
                description ="I don't have permission to perform this action."
                )
                embed .set_author (name ="Permission Error",icon_url =self .client .user .display_avatar .url )
                embed .set_thumbnail (url =emoji_url(E.ERROR))
                embed .set_footer (
                text =f"Requested by {ctx.author}",
                icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url
                )
                await ctx.reply(delete_after=10, view=V2.embed_to_v2(embed))
                return

            if isinstance (error ,discord .HTTPException ):
                embed =discord .Embed (
                color =0x000000 ,
                description ="A Discord API error occurred. Please try again later."
                )
                embed .set_author (name ="API Error",icon_url =self .client .user .display_avatar .url )
                embed .set_thumbnail (url =emoji_url(E.ERROR))
                embed .set_footer (
                text =f"Requested by {ctx.author}",
                icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url
                )
                await ctx.reply(delete_after=10, view=V2.embed_to_v2(embed))
                return

            if "database"in str (error ).lower ()or "sqlite"in str (error ).lower ():
                embed =discord .Embed (
                color =0x000000 ,
                description ="A database error occurred. Please try again later."
                )
                embed .set_author (name ="Database Error",icon_url =self .client .user .display_avatar .url )
                embed .set_thumbnail (url =emoji_url(E.ERROR))
                embed .set_footer (
                text =f"Requested by {ctx.author}",
                icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url
                )
                await ctx.reply(delete_after=10, view=V2.embed_to_v2(embed))
                return

            embed =discord .Embed (
            color =0x000000 ,
            description ="An unexpected error occurred. Please try again later."
            )
            embed .set_author (name ="Unexpected Error",icon_url =self .client .user .display_avatar .url )
            embed .set_thumbnail (url =emoji_url(E.ERROR))
            embed .set_footer (
            text =f"Requested by {ctx.author}",
            icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url
            )
            await ctx.send(delete_after=15, view=V2.embed_to_v2(embed))

        except Exception as send_error :

            logger .error (f"Failed to send error message for command {ctx.command}: {send_error}",exc_info =True )

    @commands .Cog .listener ()
    async def on_application_command_error (self ,interaction :discord .Interaction ,error ):
        logger .error (f"Application command error: {error}",exc_info =True )

        embed =discord .Embed (color =0x000000 )
        embed .set_thumbnail (url =emoji_url(E.ERROR))

        if isinstance (error ,commands .MissingPermissions ):
            missing =[perm .replace ("_"," ").replace ("guild","server").title ()for perm in error .missing_permissions ]
            fmt ="{}, and {}".format (", ".join (missing [:-1 ]),missing [-1 ])if len (missing )>2 else " and ".join (missing )
            embed .title ="Missing Permissions"
            embed .description =f"You need the **{fmt}** permission(s) to use this command."
        elif isinstance (error ,commands .BotMissingPermissions ):
            missing =[perm .replace ("_"," ").replace ("guild","server").title ()for perm in error .missing_permissions ]
            fmt ="{}, and {}".format (", ".join (missing [:-1 ]),missing [-1 ])if len (missing )>2 else " and ".join (missing )
            embed .title ="Bot Missing Permissions"
            embed .description =f"I need the **{fmt}** permission(s) to run this command."
        elif isinstance (error ,discord .Forbidden ):
            embed .title ="Permission Error"
            embed .description ="I don't have permission to perform this action."
        elif isinstance (error ,discord .NotFound ):
            embed .title ="Not Found"
            embed .description ="The requested resource was not found."
        else :
            embed .title ="Unexpected Error"
            embed .description ="An unexpected error occurred. Please try again later."

        try :
            if interaction .response .is_done ():
                await interaction.followup.send(ephemeral=True, view=V2.embed_to_v2(embed))
            else :
                await interaction.response.send_message(ephemeral=True, view=V2.embed_to_v2(embed))
        except Exception as e :
            logger .error (f"Failed to send slash command error message: {e}")
